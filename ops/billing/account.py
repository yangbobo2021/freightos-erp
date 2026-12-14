# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Post each balance change once, at the business date, in original currency."""

from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from . import lock
from .models import AccountEntry, FreightBill


def write(
    req,
    charge,
    event,
    delta,
    *,
    day=None,
    tax=0,
    payment=None,
    key="original",
    reference=None,
    inferred=False,
):
    date = day or timezone.localdate()
    if charge.workspace_id != req.workspace.pk or date > timezone.localdate():
        raise ValidationError("请核对结算公司及入账日期。")
    lock.check(req, date)
    return AccountEntry.objects.create(
        workspace=req.workspace,
        actor=req.member,
        charge=charge,
        payment=payment,
        event=event,
        delta=delta,
        tax_delta=tax,
        key=key,
        effective_on=date,
        reference=reference or charge.invoice,
        inferred=inferred,
    )


def invoice(req, c, day=None, tax=0):
    if day and c.due_on < day:
        raise ValidationError("到期日不能早于账单日期。")
    if c.direction == "AP":
        from .accruals import clear

        clear(req, c, day or min(timezone.localdate(), c.due_on))
    return write(
        req,
        c,
        "invoice",
        c.amount,
        tax=tax,
        day=day or min(timezone.localdate(), c.due_on),
        inferred=not day,
    )


def payment(req, p, reverse=False):
    return write(
        req,
        p.charge,
        "reversal" if reverse else "payment",
        p.amount if reverse else -p.amount,
        payment=p,
        day=None if reverse else p.paid_on,
        key=str(p.pk),
        reference=p.reference,
    )


def new_payments(req, charges, paid_on, reference, *, preview=False):
    lock.check(req, paid_on)
    later = AccountEntry.objects.filter(
        charge_id__in=[c.pk for c in charges],
        event__in=("invoice", "opening"),
        effective_on__gt=paid_on,
    )
    if later.filter(event="opening").exists():
        raise ValidationError("收付日不能早于期初余额交接日。")
    if later.filter(inferred=False).exists():
        raise ValidationError("收付日不能早于账单开立日，请核对预付款或日期。")

    if preview:
        return

    from ..access import record_event, revise

    for item in later.filter(inferred=True).select_related("charge"):
        previous = item.effective_on
        lock.check(req, previous)
        revise(item, effective_on=paid_on)
        record_event(
            req,
            item.charge,
            "earlier_proof",
            previous=previous,
            day=paid_on,
            reference=reference,
            inferred=True,
        )
        from .models import CostAccrual

        for cost in CostAccrual.objects.filter(
            charge_id=item.charge_id, state="cleared", closed_on__gt=paid_on
        ):
            if cost.service_on >= cost.closed_on:
                continue
            revised = max(cost.service_on, paid_on)
            record_event(
                req,
                cost,
                "earlier_proof",
                previous=cost.closed_on,
                day=revised,
                reference=reference,
            )
            revise(cost, closed_on=revised)


def changed(charges):
    # A view of a bill is stale as soon as any of its allocations changes.
    FreightBill.objects.filter(
        lines__charge_id__in=[c.pk for c in charges], lines__reserved=True
    ).update(version=F("version") + 1, updated_at=timezone.now())

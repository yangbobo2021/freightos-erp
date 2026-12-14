# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Keep unapplied opening amounts separate from both past and current billings."""

from datetime import date
from decimal import Decimal

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import Conflict, next_number, record_event, revise
from ..billing import account, lock, payment_rules
from ..billing.identity import identity
from ..billing.models import AccountEntry
from ..directory.references import party
from ..ledger import received
from ..models import Audit, Charge
from ..money import formatted
from . import evidence, intake
from .models import OpeningBalance, OpeningReturn

LINE_FIELDS = ("row", "external", "source_key", "identity", "direction", "invoice", "currency")
DATES = ("issued_on", "due_on")
MONEY = ("original", "settled", "credits", "balance")


def values(row, system):
    ref = row.get("job_reference", "")
    return dict(
        {k: row[k] for k in LINE_FIELDS},
        job_reference=ref,
        job_key=identity("job", system, ref) if ref else "",
        customer_id=row["customer"],
        **{k: date.fromisoformat(row[k]) for k in DATES},
        **{k: Decimal(row[k]) for k in MONEY},
    )


def reserve(request, batch):
    OpeningBalance.objects.bulk_create(
        [
            OpeningBalance(workspace=request.workspace, batch=batch, **values(row, batch.system))
            for row in batch.rows
        ],
        batch_size=100,
    )


def release(request, batch):
    batch.balances.filter(workspace=request.workspace, charge=None, active=True).update(
        active=False
    )


def apply(request, batch):
    ws = request.workspace
    lock.check(request, batch.cutoff)
    lines = list(batch.balances.filter(workspace=ws).select_related("customer").order_by("row"))
    if len(lines) != len(batch.rows):
        raise Conflict("期初明细与原件不一致。")
    charges = []
    for item, row in zip(lines, batch.rows, strict=True):
        customer = item.customer
        if (
            item.charge_id
            or not item.active
            or customer.workspace_id != ws.pk
            or not customer.active
            or any(getattr(item, k) != v for k, v in values(row, batch.system).items())
        ):
            raise Conflict("期初明细与原件不一致。")
        ws.sequence += 1
        charges.append(
            Charge(
                workspace=ws,
                number=f"{item.direction}{timezone.localdate():%y}{ws.sequence:05d}",
                service_customer=customer,
                directory={"party": party(customer)},
                direction=item.direction,
                item=row["item"],
                party=customer.name,
                currency=item.currency,
                amount=item.balance,
                state="invoiced",
                invoice=item.invoice,
                due_on=item.due_on,
            )
        )
    ws.save(update_fields=["sequence"])
    Charge.objects.bulk_create(charges, batch_size=100)
    entries = []
    audits = []
    for item, charge in zip(lines, charges, strict=True):
        item.charge = charge
        item.updated_at = timezone.now()
        item.version += 1
        entries.append(
            AccountEntry(
                workspace=ws,
                actor=request.member,
                charge=charge,
                event="opening",
                key=f"open:{item.pk}",
                delta=item.balance,
                effective_on=batch.cutoff,
                reference=item.invoice,
            )
        )
        audits.append(
            Audit(
                workspace=ws,
                user=request.user,
                action="opening",
                resource="charge",
                target=charge.pk,
                label=charge.number,
                changes=dict(
                    batch=batch.number,
                    row=item.row,
                    invoice=item.invoice,
                    cutoff=batch.cutoff.isoformat(),
                    amount=formatted(item.balance, item.currency),
                    currency=item.currency,
                ),
            )
        )
    OpeningBalance.objects.bulk_update(lines, ["charge", "version", "updated_at"], batch_size=100)
    AccountEntry.objects.bulk_create(entries, batch_size=100)
    Audit.objects.bulk_create(audits, batch_size=100)


def eligible(request, batch, line, day):
    c = line.charge
    if (
        not line.active
        or not c
        or c.state != "invoiced"
        or c.workspace_id != request.workspace.pk
        or c.amount != line.balance
        or c.invoice != line.invoice
        or c.currency != line.currency
        or c.service_customer_id != line.customer_id
        or c.direction != line.direction
        or received(c)
    ):
        raise Conflict("存在未冲销的收付或期初费用已变更，请核对原记录。")
    if (
        not batch.cutoff <= day <= timezone.localdate()
        or c.postings.filter(effective_on__gt=day).exists()
    ):
        raise ValidationError("转回日须在交接日和今天之间，且不得早于已发生的收付或冲回。")
    payment_rules.available([c])
    lock.check(request, day)


def request_return(request, batch, form):
    line = (
        batch.balances.select_related("charge")
        .filter(workspace=request.workspace, pk=form["line"])
        .first()
    )
    if (
        batch.state != "approved"
        or not line
        or not line.charge_id
        or line.held
        or line.charge.version != form["charge_version"]
    ):
        raise Conflict("请刷新期初明细并确认当前可转回的余额。")
    eligible(request, batch, line, form["effective_on"])
    revise(line, held=True)
    revise(line.charge)
    item = OpeningReturn.objects.create(
        workspace=request.workspace,
        number=next_number(request.workspace, "OR"),
        line=line,
        preparer=request.member,
        charge_version=line.charge.version,
        effective_on=form["effective_on"],
        reason=form["reason"],
    )
    record_event(
        request,
        line.charge,
        "opening_hold",
        batch=batch.number,
        adjustment=item.number,
        reason=item.reason,
    )
    revise(batch)
    record_event(
        request,
        item,
        "opening_request",
        charge=line.charge.number,
        batch=batch.number,
        day=item.effective_on,
        reason=item.reason,
    )


def release_return(request, batch, pk):
    item = (
        OpeningReturn.objects.filter(
            workspace=request.workspace, line__batch=batch, line__workspace=request.workspace, pk=pk
        )
        .select_related("line__charge", "preparer")
        .first()
    )
    if not item:
        raise Conflict("请核对期初转回申请。")
    changes = intake.decision(request, item, confirmation(item))
    line = item.line
    charge = line.charge
    if not line.held or not charge or charge.workspace_id != request.workspace.pk:
        raise Conflict("请核对期初转回申请。")
    if changes["state"] == "approved":
        if item.charge_version != charge.version:
            raise Conflict("费用已变化，请退回并重新申请。")
        eligible(request, batch, line, item.effective_on)
        account.write(
            request,
            charge,
            "opening_return",
            -charge.amount,
            day=item.effective_on,
            key=str(item.pk),
            reference=charge.invoice,
        )
        revise(charge, state="void", void_reason=item.reason)
        revise(line, active=False, held=False)
    else:
        revise(charge)
        revise(line, held=False)
    revise(item, **changes)
    revise(batch)
    record_event(
        request,
        charge,
        "opening_return",
        batch=batch.number,
        adjustment=item.number,
        state=item.state,
        reason=item.reason,
    )
    record_event(
        request,
        item,
        "opening_review",
        state=item.state,
        comment=item.comment,
        charge=charge.number,
    )


def confirmation(item):
    return intake.digest(
        [
            item.pk,
            item.workspace_id,
            item.version,
            item.line_id,
            item.charge_version,
            item.effective_on,
            item.reason,
            item.preparer_id,
        ]
    )


def links(batch):
    items = list(
        batch.balances.filter(workspace_id=batch.workspace_id)
        .select_related("charge")
        .prefetch_related("charge__payments")
    )
    jobs = (
        evidence.counterparts(batch.workspace_id, (r.job_key for r in items))
        if batch.state == "approved"
        else {}
    )
    return {
        line.row: dict(
            line=line.pk,
            active=line.active,
            prior_job=evidence.binding(line, batch, jobs) if batch.state == "approved" else None,
            held=line.held,
            charge=line.charge_id,
            number=line.charge.number if line.charge_id else "",
            state=line.charge.state if line.charge_id else "",
            charge_version=line.charge.version if line.charge_id else None,
            remaining=formatted(line.balance - received(line.charge), line.currency)
            if line.charge_id and line.active
            else None,
        )
        for line in items
    }

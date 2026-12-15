# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Independently approved reductions against immutable freight bill lines."""

from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

from ..access import Conflict, next_number, record_event, revise
from ..care.models import ServicePosting
from ..charge_sources import ensure_editable
from ..localization import message as localized
from ..models import Charge
from ..money import formatted, require_amount
from . import account
from .identity import check_reference
from .models import AccountEntry, BillCredit
from .service import check_state


class CreditLine(serializers.Serializer):
    charge = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    amount = serializers.DecimalField(17, 3, min_value=Decimal("0.001"))
    tax = serializers.DecimalField(17, 3, min_value=Decimal("0"), default=Decimal("0"))


class RequestCredit(serializers.Serializer):
    kind = serializers.ChoiceField(choices=("reduce", "reverse", "replace"))
    issued_on = serializers.DateField()
    reference = serializers.CharField(max_length=100)
    reason = serializers.CharField(max_length=300)
    evidence = serializers.CharField(max_length=300)
    items = CreditLine(many=True, max_length=100, required=False, default=list)


def reviewable(b, day):
    if not b.issue_on <= day <= timezone.localdate():
        raise ValidationError("更正日期须在原账单日期与今天之间。")
    if b.credits.filter(state="approved", issued_on__gt=day).exists():
        raise ValidationError("本次更正不能早于已批准的更正。")


def adjustments(b, kind, items, day):
    lines = {x.charge_id: x for x in b.current_lines if x.charge.state != "void"}
    given = {v["charge"]: v for v in items}
    if kind == "reduce":
        if not items or len(given) != len(items) or not given.keys() <= lines.keys():
            raise ValidationError("折让明细必须是本单有效的不同费用。")
    elif items:
        raise ValidationError("整单更正不接受单独的折让明细。")
    if not lines:
        raise ValidationError("账单已全部冲销。")
    tax = {}
    for pk, change in AccountEntry.objects.filter(charge_id__in=lines).values_list(
        "charge_id", "tax_delta"
    ):
        tax[pk] = tax.get(pk, Decimal(0)) + change
    if AccountEntry.objects.filter(
        charge_id__in=given or lines, event__in=("payment", "reversal"), effective_on__gt=day
    ).exists():
        raise ValidationError("更正日不能早于所选费用的收付款或冲销日。")
    results = []

    def cash(v):
        return formatted(v, b.currency)

    for pk, line in lines.items():
        if kind == "reduce" and pk not in given:
            continue
        c = line.charge
        ensure_editable(c)
        if c.hub_sources.filter(state__in=("review", "issued")).exists():
            raise ValidationError("该应收用于枢纽结算，请先处理分润凭据。")
        paid = sum(p.amount for p in c.payments.all() if not p.reversed_reason)
        prev = tax.get(pk, Decimal(0))
        if kind != "reduce" and paid:
            raise ValidationError("请先冲回该账单的全部有效核销。")
        if kind == "reduce":
            delta = require_amount(given[pk]["amount"], b.currency)
            tax_delta = require_amount(given[pk]["tax"], b.currency, positive=False)
        else:
            delta, tax_delta = c.amount, prev
        after = c.amount - delta
        if delta <= 0 or after < paid or tax_delta > min(prev, delta) or prev - tax_delta > after:
            raise ValidationError(
                localized("{0} 折让不能超过未结金额，税额与未税额不能为负。", c.number)
            )
        if c.state != "invoiced" or not line.reserved:
            raise Conflict()
        results.append(
            dict(
                charge=c.pk,
                number=c.number,
                version=c.version,
                sequence=line.sequence,
                item=c.item,
                job=line.shipment["number"],
                before=cash(c.amount),
                before_tax=cash(prev),
                amount=cash(delta),
                tax=cash(tax_delta),
                after=cash(after),
                after_tax=cash(prev - tax_delta),
                paid=cash(paid),
            )
        )
    if (
        kind == "reduce"
        and len(results) == len(lines)
        and all(Decimal(x["after"]) == 0 for x in results)
    ):
        raise ValidationError("全额更正请使用整单冲销。")
    return results


def check_gateway(b, posting):
    origin = getattr(b, "gateway_posting", None)
    if origin or posting:
        if not origin or not posting or origin != posting or posting.workspace_id != b.workspace_id:
            raise ValidationError("请在代理分润中处理同批账单的整组冲销。")


def propose(req, b, *, payload=None, note=None, identity=None, posting=None):
    check_gateway(b, posting)
    check_state(b, ("held", "issued"))
    if b.funds_lines.filter(active=True).exists():
        raise ValidationError("请先撤回该账单的待办付款申请。")
    form = RequestCredit(data=payload if payload is not None else req.data)
    form.is_valid(raise_exception=True)
    d = dict(form.validated_data)
    from .lock import check

    check(req, d["issued_on"])
    reviewable(b, d["issued_on"])
    rows = adjustments(b, d["kind"], d.pop("items"), d["issued_on"])
    digest = (
        identity if note else check_reference(req.workspace, b.direction, b.party, d["reference"])
    )
    credit = BillCredit.objects.create(
        workspace=req.workspace,
        number=next_number(req.workspace, "CN" if b.direction == "AR" else "VC"),
        bill=b,
        prepared=req.member,
        identity=digest,
        supplier_note=note,
        **d,
        lines={"previous": b.state, "items": rows},
    )
    revise(b, state="adjusting")
    record_event(
        req,
        b,
        "credit_proposed",
        number=credit.number,
        reference=credit.reference,
        reason=credit.reason,
        kind=credit.kind,
    )

    return credit


def decide(req, b, decision, reason, *, note_id=None, posting=None):
    check_gateway(b, posting)
    check_state(b, ("adjusting",))
    credit = b.credits.filter(state="pending").first()
    if not credit:
        raise Conflict()
    if credit.supplier_note_id != note_id:
        raise ValidationError("请从供应商贷项原件整批复核。")
    if decision != "withdraw" and req.member.pk == credit.prepared_id:
        raise PermissionDenied("请由另一位财务或主管复核更正。")
    if decision == "withdraw" and req.member.pk != credit.prepared_id:
        raise PermissionDenied("仅发起人可撤回本次更正申请。")
    old = credit.lines["previous"]
    if decision == "approve":
        reviewable(b, credit.issued_on)
        lines = credit.lines["items"]
        inputs = [dict(charge=x["charge"], amount=x["amount"], tax=x["tax"]) for x in lines]
        current = adjustments(
            b, credit.kind, inputs if credit.kind == "reduce" else [], credit.issued_on
        )
        if lines != current:
            raise Conflict("费用或核销发生变化，请退回重新核对。")
        if old == "held" and credit.kind == "reduce":
            # An open dispute stays active after a partial credit unless the last open amount is extinguished.
            remaining = {x.charge_id for x in b.current_lines if x.charge.state == "invoiced"}
            remaining -= {v["charge"] for v in lines if Decimal(v["after"]) == Decimal(v["paid"])}
            if not remaining:
                old = "issued"
        charges = {r.charge_id: r.charge for r in b.current_lines}
        for row in lines:
            post_credit(req, charges[row["charge"]], credit, row)
        revise(b, state="void" if credit.kind != "reduce" else old)
    else:
        revise(b, state=old)
    state = {"approve": "approved", "reject": "rejected", "withdraw": "withdrawn"}[decision]
    revise(credit, state=state, reviewed=req.member, decision=reason, reviewed_at=timezone.now())
    record_event(req, b, "credit_" + state, number=credit.number, reason=reason)


def post_credit(req, c, credit, row):
    after = Decimal(row["after"])
    if not after:
        revise(c, state="void", void_reason=credit.reason)
    else:
        revise(c, amount=after, state="paid" if after == Decimal(row["paid"]) else "invoiced")
    account.write(
        req,
        c,
        "credit",
        -Decimal(row["amount"]),
        key=credit.number,
        day=credit.issued_on,
        tax=-Decimal(row["tax"]),
        reference=credit.reference,
    )
    record_event(
        req,
        c,
        "credit",
        number=credit.number,
        before=row["before"],
        after=row["after"],
        reason=credit.reason,
    )
    if credit.kind == "replace":
        new = Charge.objects.create(
            workspace=req.workspace,
            number=next_number(req.workspace, c.direction),
            shipment=c.shipment,
            direction=c.direction,
            party=c.party,
            item=c.item,
            cost_stage=c.cost_stage,
            currency=c.currency,
            amount=Decimal(row["before"]),
        )
        if source := getattr(c, "service_posting", None):
            if source.workspace_id != c.workspace_id or source.side != c.direction:
                raise Conflict()
            ServicePosting.objects.create(
                workspace=req.workspace,
                plan_id=source.plan_id,
                charge=new,
                replaces=c,
                position=source.position,
                side=source.side,
            )
        row.update(replacement=new.pk, replacement_number=new.number)
        record_event(req, new, "reissue", charge=c.number, credit=credit.number, amount=new.amount)
        record_event(req, c.shipment, "charge", charge=new.number)


def list_credits(b):
    return [
        dict(
            id=x.pk,
            source=x.supplier_note.source_id if x.supplier_note_id else None,
            number=x.number,
            state=x.state,
            reference=x.reference,
            kind=x.kind,
            issued_on=x.issued_on,
            reason=x.reason,
            evidence=x.evidence,
            prepared=x.prepared.user.username,
            reviewed=x.reviewed.user.username if x.reviewed_id else "",
            decision=x.decision,
            items=x.lines["items"],
            amount=formatted(sum(Decimal(line["amount"]) for line in x.lines["items"]), b.currency),
            tax=formatted(sum(Decimal(line["tax"]) for line in x.lines["items"]), b.currency),
        )
        for x in b.credits.select_related("prepared__user", "reviewed__user", "supplier_note")
    ]

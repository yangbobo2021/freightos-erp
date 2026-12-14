# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Book a group atomically against the original shipment charges."""

from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

from ..access import Conflict, next_number, record_event, revise
from ..charge_sources import ensure_editable, manual, with_sources
from ..localization import message as localized
from ..models import Charge
from ..money import require_amount
from . import account
from .identity import check_reference
from .models import BillEdition, BillLine, FreightBill
from .snapshot import header, office_of, references

DRAFT = ("draft", "returned")


def note(length=300):
    return serializers.CharField(max_length=length, required=False, default="", allow_blank=True)


class Entry(serializers.Serializer):
    charge = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    version = serializers.IntegerField(min_value=1)
    amount = serializers.DecimalField(17, 3, min_value=Decimal("0.001"))
    tax = serializers.DecimalField(17, 3, min_value=Decimal(0), default=Decimal(0))
    reason = note()
    note = note()


class Form(serializers.Serializer):
    reference = note(100)
    issue_on = serializers.DateField()
    due_on = serializers.DateField()
    address = note(400)
    tax_id = note(90)
    memo = note(1600)
    evidence = note()
    lines = Entry(many=True, allow_empty=False, max_length=100)
    submit = serializers.BooleanField(default=False)


def check_state(b, allowed):
    if b.state not in allowed:
        raise ValidationError("当前账单状态不允许该操作。")


def eligible(c):
    ensure_editable(c)
    if c.state != "estimated" or c.pass_through or not c.shipment_id:
        raise ValidationError("请只选未登记的单票预估费用。")
    manual(c)


def group(c):
    return c.direction, c.party, c.currency


def updated_lines(req, data):
    ids = {v["charge"] for v in data}
    if len(data) != len(ids):
        raise ValidationError("同一费用不能重复入账。")
    ws = req.workspace
    charges = (
        with_sources(Charge.objects.filter(workspace=ws), ws)
        .select_related("shipment__consol")
        .in_bulk(ids)
    )
    if len(charges) != len(ids) or any(charges[v["charge"]].version != v["version"] for v in data):
        raise Conflict("费用已变化或不存在，请刷新后重试。")
    if len({group(c) for c in charges.values()}) != 1:
        raise ValidationError("往来单位、币种、收付方向必须一致。")
    identities = {c.directory["party"]["id"] for c in charges.values() if c.directory.get("party")}
    if len(identities) > 1:
        raise ValidationError("同名单位的资料编号不同，请逐一核对并分别组单。")
    lines = []
    for index, row in enumerate(data, 1):
        c = charges[row["charge"]]
        eligible(c)
        gross = require_amount(row["amount"], c.currency)
        tax = require_amount(row["tax"], c.currency, positive=False)
        if tax > gross:
            raise ValidationError(localized("第 {0} 行内含税不能超过该行金额。", index))
        if gross != c.amount and not row["reason"]:
            raise ValidationError(localized("请填写第 {0} 行金额与预估不同的原因。", index))
        lines.append(
            BillLine(
                workspace=ws,
                sequence=index,
                charge=c,
                charge_version=c.version,
                shipment=references(c.shipment),
                item=c.item,
                estimate=c.amount,
                amount=gross,
                tax=tax,
                reason=row["reason"],
                note=row["note"],
            )
        )
    return lines


def draft(req, existing=None, *, payload=None, run=None):
    if existing and hasattr(existing, "supplier_link"):
        raise ValidationError("此账单依据供应商原件生成。请撤销退回单后重新从原件核对。")
    form = Form(data=payload if payload is not None else req.data)
    form.is_valid(raise_exception=True)
    d = dict(form.validated_data)
    ws = req.workspace
    submitting = d.pop("submit")
    if d["due_on"] < d["issue_on"]:
        raise ValidationError("到期日不能早于账单日期。")
    if existing:
        check_state(existing, DRAFT)
        BillEdition.objects.create(
            workspace=ws, bill=existing, edition=existing.edition, header=header(existing)
        )
        existing.lines.filter(reserved=True).update(reserved=False)
    lines = updated_lines(req, d.pop("lines"))
    direction, party, currency = group(lines[0].charge)
    number = existing.number if existing else next_number(ws, "BI" if direction == "AR" else "VB")
    if existing and group(existing) != (direction, party, currency):
        raise ValidationError("更换结算对象、方向或币种需要另建账单。")
    if direction == "AR" and not d["reference"]:
        d["reference"] = number
    d.update(
        office=office_of(ws),
        preparer=req.member,
        reviewer=None,
        submitted_at=None,
        reason="",
        state="draft",
        identity=check_reference(
            ws, direction, party, d["reference"], own=existing.pk if existing else None
        )
        if d["reference"]
        else "",
    )
    if existing:
        b = existing
        revise(b, edition=b.edition + 1, **d)
    else:
        b = FreightBill.objects.create(
            workspace=ws,
            direction=direction,
            party=party,
            currency=currency,
            number=number,
            run=run,
            **d,
        )
    for line in lines:
        line.bill = b
        line.edition = b.edition
    BillLine.objects.bulk_create(lines)
    record_event(
        req,
        b,
        "revise" if existing else "create",
        edition=b.edition,
        source=[r.charge.number for r in lines],
        amount=sum(r.amount for r in lines),
        currency=b.currency,
    )
    if submitting:
        submit(req, b)
    return b


def validated(req, b):
    if not b.reference or (b.direction == "AP" and not b.evidence):
        raise ValidationError("请核对账单号，应付账单还需要供应商凭据。")
    if b.issue_on > timezone.localdate():
        raise ValidationError("账单日期晚于今天，请在开立日再提交。")
    if office_of(req.workspace) != b.office:
        raise Conflict("公司抬头已变化，请更新草稿。")
    check_reference(req.workspace, b.direction, b.party, b.reference, own=b.pk)
    records = list(b.lines.select_related("charge__shipment__consol").filter(edition=b.edition))
    verify_draft(b, records)
    if b.run_id:
        from .receivables import ensure_account

        ensure_account(req, b, records)
    return records


def verify_draft(b, records):
    """Both the comparison and posting must refer to the same current business."""
    if not records:
        raise Conflict()
    for r in records:
        c = r.charge
        ensure_editable(c)
        if (
            not r.reserved
            or c.workspace_id != b.workspace_id
            or group(b) != group(c)
            or c.pass_through
            or c.state != "estimated"
            or c.version != r.charge_version
            or c.amount != r.estimate
            or c.item != r.item
            or not c.shipment_id
            or references(c.shipment) != r.shipment
        ):
            raise Conflict("费用或运输信息已变化，请退回并更新草稿。")
    if b.direction == "AP":
        from ..payables.distribute import verify_review

        verify_review(b, records)


def submit(req, b):
    from .lock import check

    check_state(b, ("draft",))
    check(req, b.issue_on)
    if b.preparer_id != req.member.pk:
        raise PermissionDenied("请由制单人送审，接手前请先更新草稿。")
    validated(req, b)
    revise(b, state="review", submitted_at=timezone.now())
    record_event(req, b, "submit", edition=b.edition, reference=b.reference)


def review(req, b, reason=None):
    check_state(b, ("review",))
    if b.preparer_id == req.member.pk:
        raise PermissionDenied("请由制单人以外的财务或主管复核。")
    if reason:
        revise(b, state="returned", reviewer=req.member, reason=reason)
        record_event(req, b, "return", edition=b.edition, reason=reason)
        return
    from .impact import capture

    rows = validated(req, b)
    comparison = capture(req, b, rows)
    for line in rows:
        c = line.charge
        revise(c, state="invoiced", invoice=b.reference, due_on=b.due_on, amount=line.amount)
        account.invoice(req, c, b.issue_on, line.tax)
        record_event(
            req,
            c,
            "invoice",
            source=b.number,
            edition=b.edition,
            invoice=b.reference,
            issue_on=b.issue_on,
            due=b.due_on,
            estimate=line.estimate,
            amount=line.amount,
            tax=line.tax,
            reason=line.reason,
        )
    revise(b, state="issued", reviewer=req.member, approved_at=timezone.now())
    record_event(
        req,
        b,
        "approve",
        edition=b.edition,
        reference=b.reference,
        amount=sum(r.amount for r in rows),
        currency=b.currency,
        comparison=comparison.digest,
        compared=comparison.confirmed,
    )


def cancel(req, b, reason):
    check_state(b, (*DRAFT, "review"))
    b.lines.filter(reserved=True).update(reserved=False)
    revise(b, state="cancelled", reason=reason, identity="")
    record_event(req, b, "cancel", edition=b.edition, reason=reason)

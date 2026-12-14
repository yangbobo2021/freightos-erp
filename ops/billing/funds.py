# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Request, approve and record supplier payments, customer deposits and refunds.

Nothing in this service transmits an instruction or debits a bank account.
"""

from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

from ..access import LEADS, Conflict, next_number, record_event, revise
from ..charge_sources import ensure_editable, payable, with_sources
from ..ledger import Allocation, received, settle
from ..models import CURRENCIES, Charge, Shipment
from ..money import cash, require_amount
from ..records import ScopedKey, ensure_open, text_input
from . import allocation, payment_rules
from .identity import reservation
from .models import FundsMovement, FundsOrder, ReservedPayment

ACTIVE = ("review", "approved")


def amount_field():
    return serializers.DecimalField(19, 3, min_value=Decimal("0.001"))


class Details(serializers.Serializer):
    amount = amount_field()
    planned_on = serializers.DateField()
    reason = serializers.CharField(max_length=300)
    evidence = serializers.CharField(max_length=300)


class Advance(Details):
    shipment = ScopedKey(queryset=Shipment.objects.all())
    direction = serializers.ChoiceField(choices=("AP", "AR"))
    party = serializers.CharField(max_length=160)
    currency = serializers.ChoiceField(choices=CURRENCIES)


class Request(Details):
    items = Allocation(many=True, allow_empty=False, max_length=100)
    bills = allocation.Selection(many=True, allow_empty=False, max_length=100, required=False)


class Proof(serializers.Serializer):
    paid_on = serializers.DateField()
    amount = amount_field()
    reference = serializers.CharField(max_length=100)
    evidence = serializers.CharField(max_length=300)


class Offset(serializers.Serializer):
    applied_on = serializers.DateField()
    evidence = serializers.CharField(max_length=300)
    items = Allocation(many=True, allow_empty=False, max_length=100)


def read(req, form, *, payload=None):
    instance = form(data=req.data if payload is None else payload, context={"request": req})
    instance.is_valid(raise_exception=True)
    return dict(instance.validated_data)


def funds_status(order, *states):
    if order.state not in states:
        raise Conflict("申请状态已变更，请刷新后处理。")


def valid_advance(source, amount, *, allow=None, day=None):
    funds_status(source, "available")
    if source.kind != "advance":
        raise ValidationError("请选择已经收付的预款。")
    ensure_open(source.shipment)
    if source.refunds.filter(state__in=ACTIVE).exclude(pk=allow).exists():
        raise Conflict("请先处理待办的预款退回申请。")
    if amount > source.remaining or cash(amount, source.currency) != amount:
        raise ValidationError("金额超出预款可用余额或币种精度。")
    if day and (day < source.last_on or day > timezone.localdate()):
        raise ValidationError("请按预款收付、抵扣和退回的先后顺序登记。")


def charge_set(req, items, total, *, order=None):
    ids = {x["charge"] for x in items}
    if len(ids) != len(items):
        raise ValidationError("请勿重复选择同一笔费用。")
    rows = (
        with_sources(Charge.objects.filter(workspace=req.workspace), req.workspace)
        .prefetch_related("payments")
        .in_bulk(ids)
    )
    if len(rows) != len(ids) or any(rows[x["charge"]].version != x["version"] for x in items):
        raise Conflict("费用或核销情况已变化，请重新核对。")
    if len({(x.direction, x.party, x.currency) for x in rows.values()}) != 1:
        raise ValidationError("往来单位、收付方向和币种必须一致。")
    payment_rules.available(rows.values(), order)
    if sum(i["amount"] for i in items) != total:
        raise ValidationError("申请合计与费用分摊不一致。")
    entries = []
    for item in items:
        c = rows[item["charge"]]
        ensure_editable(c)
        payable(c)
        amount = require_amount(item["amount"], c.currency)
        if c.state != "invoiced" or amount > c.amount - received(c):
            raise ValidationError("请选择未结清的账单，且金额不能超过可用余额。")
        entries.append((c, amount))
    return entries


def new(req, kind, **data):
    o = FundsOrder.objects.create(
        workspace=req.workspace,
        number=next_number(req.workspace, "FR"),
        kind=kind,
        applicant=req.member,
        **data,
    )
    record_event(
        req,
        o,
        "submit",
        kind=kind,
        party=o.party,
        currency=o.currency,
        amount=o.amount,
        direction=o.direction,
        reason=o.reason,
        planned_on=o.planned_on,
    )
    return o


def request_order(req):
    kind = serializers.ChoiceField(choices=("advance", "payment")).run_validation(
        req.data.get("kind")
    )
    if kind == "advance":
        fields = read(req, Advance)
        ensure_open(fields["shipment"])
        require_amount(fields["amount"], fields["currency"])
        return new(req, kind, **fields)
    return payment_request(req)


def payment_request(req, *, payload=None):
    fields = read(req, Request, payload=payload)
    if "bills" in fields:
        allocation.check(req, fields)
        fields.pop("bills")
    rows = charge_set(req, fields.pop("items"), fields["amount"])
    first = rows[0][0]
    if first.direction != "AP":
        raise ValidationError("普通付款申请仅适用于应付账单。")
    o = new(req, "payment", party=first.party, direction="AP", currency=first.currency, **fields)
    reserved = []
    for c, amount in rows:
        line = reservation(c)
        reserved.append(
            ReservedPayment(
                workspace=req.workspace,
                order=o,
                charge=c,
                charge_version=c.version,
                amount=amount,
                open_amount=c.amount - received(c),
                bill=line.bill if line else None,
                bill_version=line.bill.version if line else None,
            )
        )
    ReservedPayment.objects.bulk_create(reserved)
    return o


def refund(req, source):
    data = read(req, Details)
    valid_advance(source, data["amount"])
    if data["planned_on"] < source.last_on:
        raise ValidationError("退款计划不能早于上一次预款变动。")
    o = new(
        req,
        "refund",
        direction="AR" if source.direction == "AP" else "AP",
        currency=source.currency,
        party=source.party,
        shipment=source.shipment,
        source=source,
        **data,
    )
    revise(source)
    record_event(req, source, "refund_request", number=o.number, amount=o.amount)
    return o


def check(req, o):
    if o.kind == "advance":
        ensure_open(o.shipment)
    elif o.kind == "refund":
        valid_advance(o.source, o.amount, allow=o.pk)
    else:
        lines = list(o.lines.all())
        if not lines or any(
            not line.active or (line.bill_id and line.bill_version != line.bill.version)
            for line in lines
        ):
            raise Conflict("原账单或付款申请发生变化，请撤回后重新申请。")
        items = [dict(charge=x.charge_id, version=x.charge_version, amount=x.amount) for x in lines]
        entries = charge_set(req, items, o.amount, order=o)
        if any(
            (c.party, c.currency, c.direction) != (o.party, o.currency, o.direction)
            for c, _ in entries
        ):
            raise Conflict()
        return entries


def release(req, o):
    o.lines.filter(active=True).update(active=False)
    if o.kind == "refund":
        revise(o.source)
        record_event(req, o.source, "refund_closed", number=o.number, state=o.state)


def decide(req, o):
    funds_status(o, "review")
    if o.applicant.user_id == req.user.pk:
        raise PermissionDenied("请由另一名有权限的同事复核。")
    accept = serializers.BooleanField().run_validation(req.data.get("approve"))
    opinion = text_input(req, "opinion")
    if accept:
        check(req, o)
    revise(
        o,
        reviewer=req.member,
        opinion=opinion,
        reviewed_at=timezone.now(),
        state="approved" if accept else "rejected",
    )
    if not accept:
        release(req, o)
    record_event(req, o, o.state, opinion=opinion)


def cancel(req, o):
    funds_status(o, *ACTIVE)
    if o.applicant != req.member and req.member.role not in LEADS:
        raise PermissionDenied("仅申请人或主管可撤回。")
    reason = text_input(req, "reason")
    revise(
        o,
        state="cancelled",
        cancelled_at=timezone.now(),
        cancelled_by=req.member,
        cancellation=reason,
    )
    release(req, o)
    record_event(req, o, "cancel", reason=reason)


def entry(req, o, group, kind, evidence):
    FundsMovement.objects.create(
        order=o, workspace=req.workspace, remittance=group, kind=kind, evidence=evidence
    )
    record_event(
        req,
        o,
        kind,
        number=group.number,
        reference=group.reference,
        amount=group.amount,
        currency=group.currency,
        paid_on=group.paid_on,
    )
    record_event(req, group, "funds", order=o.number, kind=kind)


def consume(req, o, value, day, number):
    balance = o.remaining - value
    revise(o, remaining=balance, state="available" if balance else "used", last_on=day)
    record_event(req, o, "consume", amount=value, remaining=balance, day=day, number=number)


def record(req, o):
    funds_status(o, "approved")
    payment_rules.same_currency(req, o.currency)
    data = read(req, Proof)
    if data["amount"] != o.amount:
        raise ValidationError("实际金额与批复不符，请核对凭据或重新申请。")
    rows = check(req, o)
    day = data["paid_on"]
    ref = data["reference"]
    if o.kind == "payment":
        group = settle(req, rows, day, ref, o.amount, order=o)
        o.lines.filter(active=True).update(active=False)
    else:
        group = payment_rules.bank_entry(req, o.direction, o.party, o.currency, ref, o.amount, day)
        if o.kind == "refund":
            valid_advance(o.source, o.amount, allow=o.pk, day=day)
            consume(req, o.source, o.amount, day, o.number)
    entry(req, o, group, o.kind, data["evidence"])
    if o.kind == "advance":
        revise(o, state="available", remaining=o.amount, last_on=day)
    else:
        revise(o, state="posted", last_on=day)


def offset(req, o):
    data = read(req, Offset)
    items = data["items"]
    amount = sum(x["amount"] for x in items)
    day = data["applied_on"]
    valid_advance(o, amount, day=day)
    entries = charge_set(req, items, amount)
    if any(
        (c.party, c.currency, c.direction, c.shipment_id)
        != (o.party, o.currency, o.direction, o.shipment_id)
        for c, _ in entries
    ):
        raise ValidationError("预款只能抵扣本票同单位、同收付方向、同币种的账单。")
    ref = f"{payment_rules.OFFSET}{o.number}/{o.version}"
    group = settle(req, entries, day, ref, amount, order=o)
    entry(req, o, group, "offset", data["evidence"])
    consume(req, o, amount, day, group.number)

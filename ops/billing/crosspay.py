# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Prove, apportion and post a bank transfer in a different currency from the bills.

The remittance is in bank currency. Each Payment clears the receivable or
payable in its own currency. No live FX quote or reporting table is used.
"""

import hashlib
import json
from decimal import localcontext

from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..access import Conflict, record_event, revise, scoped
from ..ledger import Allocation, received, settle
from ..models import CURRENCIES, Payment
from ..money import distribute, formatted, require_amount
from . import account, allocation, funds, payment_rules
from .identity import reservation
from .models import BankShare, Conversion, FundsOrder


class Instruction(serializers.Serializer):
    paid_on = serializers.DateField()
    reference = serializers.CharField(max_length=100)
    amount = funds.amount_field()
    currency = serializers.ChoiceField(choices=CURRENCIES)
    bank_amount = funds.amount_field()
    bank_currency = serializers.ChoiceField(choices=CURRENCIES)
    evidence = serializers.CharField(max_length=300)
    terms = serializers.CharField(max_length=300)
    items = Allocation(many=True, max_length=100, allow_empty=False, required=False)
    bills = allocation.Selection(many=True, max_length=100, allow_empty=False, required=False)
    order = allocation.Selection(required=False)


def equivalent(bank, applied):
    # Display only. Round neither the input amounts nor allocations using this quotient.
    with localcontext() as ctx:
        ctx.prec = 16
        value = bank / applied
    return format(value.normalize(), "f")


def proof(group, *, private):
    fx = group.conversion
    result = dict(
        currency=fx.applied_currency,
        amount=formatted(fx.applied_amount, fx.applied_currency),
        bank_currency=group.currency,
        bank_amount=formatted(group.amount, group.currency),
        rate=equivalent(group.amount, fx.applied_amount),
    )
    if private:
        result.update(terms=fx.terms, evidence=fx.evidence)
    return result


def charges(req, d):
    order = None
    if data := d.get("order"):
        if "items" in d or "bills" in d:
            raise ValidationError("已批付款请使用原申请的全部分摊。")
        order = scoped(req, FundsOrder, data["id"])
        if order.version != data["version"] or order.kind != "payment" or order.state != "approved":
            raise Conflict("请重新核对已批准的供应商付款申请。")
        if order.amount != d["amount"]:
            raise ValidationError("实际金额与批复不符，请核对凭据或重新申请。")
        entries = funds.check(req, order)
    else:
        if "items" not in d:
            raise ValidationError("请先选择原币核销项目。")
        if "bills" in d:
            allocation.check(req, d)
        entries = funds.charge_set(req, d["items"], d["amount"])
    rows = sorted(entries, key=lambda pair: (pair[0].number, pair[0].pk))
    first = rows[0][0]
    if first.currency != d["currency"] or first.currency == d["bank_currency"]:
        raise ValidationError("请核对原账币种并选择不同的银行币种。")
    if any(
        (c.directory.get("party") or {}).get("id") != (first.directory.get("party") or {}).get("id")
        for c, _ in rows
    ):
        raise ValidationError("所选费用的结算档案不一致，请分开核实。")
    if Payment.objects.filter(
        workspace=req.workspace,
        charge_id__in=[c.pk for c, _ in rows],
        reference__iexact=d["reference"],
    ).exists():
        raise Conflict("此费用已使用同一收付凭据。")
    payment_rules.check(req, rows, order)
    account.new_payments(req, [c for c, _ in rows], d["paid_on"], d["reference"], preview=True)
    payment_rules.bank_identity(
        req, first.direction, first.party, d["bank_currency"], d["reference"], d["paid_on"]
    )
    return order, rows


def detail(c, amount, bank, code):
    reserved = reservation(c)
    return dict(
        charge=c.pk,
        version=c.version,
        number=c.number,
        item=c.item,
        shipment=c.shipment_id,
        job=c.shipment.number if c.shipment_id else "",
        invoice=c.invoice,
        bill=reserved.bill_id if reserved else None,
        bill_version=reserved.bill.version if reserved else None,
        amount=formatted(amount, c.currency),
        balance=formatted(c.amount - received(c), c.currency),
        bank_amount=formatted(bank, code),
    )


def handle(req, *, confirm):
    d = funds.read(req, Instruction)
    amount = require_amount(d["amount"], d["currency"])
    code = d["bank_currency"]
    bank = require_amount(d["bank_amount"], code)
    order, rows = charges(req, d)
    parts = distribute(bank, [v for _, v in rows], code)
    first = rows[0][0]
    data = dict(
        direction=first.direction,
        party=first.party,
        currency=first.currency,
        amount=formatted(amount, first.currency),
        bank_amount=formatted(bank, code),
        bank_currency=code,
        rate=equivalent(bank, amount),
        reference=d["reference"],
        paid_on=str(d["paid_on"]),
        order=order.number if order else "",
        terms=d["terms"],
        evidence=d["evidence"],
        items=[detail(c, a, p, code) for (c, a), p in zip(rows, parts, strict=True)],
    )
    facts = [
        req.workspace.pk,
        req.member.pk,
        req.workspace.payment_review,
        order.version if order else None,
        data,
    ]
    digest = hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()
    if not confirm:
        return dict(data, digest=digest)
    if req.data.get("checked") is not True or req.data.get("digest") != digest:
        raise Conflict("请先核对两端金额、银行凭据与当前分摊再确认。")
    conversion = dict(
        bank_currency=code,
        bank_amount=bank,
        shares=parts,
        digest=digest,
        terms=d["terms"],
        evidence=d["evidence"],
    )
    group = settle(
        req, rows, d["paid_on"], d["reference"], amount, order=order, conversion=conversion
    )
    if order:
        funds.release(req, order)
        funds.entry(req, order, group, order.kind, d["evidence"])
        revise(order, state="posted", last_on=d["paid_on"])
    return group


def record(req, group, applied, conversion):
    fx = Conversion.objects.create(
        workspace=req.workspace,
        remittance=group,
        applied_currency=applied[0].charge.currency,
        applied_amount=sum(p.amount for p in applied),
        terms=conversion["terms"],
        evidence=conversion["evidence"],
        digest=conversion["digest"],
    )
    BankShare.objects.bulk_create(
        [
            BankShare(workspace=req.workspace, conversion=fx, payment=p, bank_amount=amount)
            for p, amount in zip(applied, conversion["shares"], strict=True)
        ]
    )
    whole(group, applied)
    record_event(req, group, "exchange", digest=fx.digest, **proof(group, private=False))


def whole(group, payments):
    fx = group.conversion
    parts = dict(fx.shares.values_list("payment_id", "bank_amount"))
    if (
        group.currency == fx.applied_currency
        or {p.pk for p in payments} != set(parts)
        or len(payments) != len(parts)
        or sum(parts.values()) != group.amount
        or sum(p.amount for p in payments) != fx.applied_amount
        or any(
            p.remittance_id != group.pk
            or p.charge.currency != fx.applied_currency
            or p.charge.direction != group.direction
            or p.charge.party != group.party
            or p.workspace_id != group.workspace_id
            or p.reversed_reason
            for p in payments
        )
    ):
        raise ValidationError("异币收付须按原分摊整笔冲回，请核对实际流水。")

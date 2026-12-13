# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Select whole bills once and preview the exact open charges used by a payment."""

from decimal import Decimal

from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..access import Conflict
from ..money import cash, formatted
from .models import BillLine, FreightBill


class Selection(serializers.Serializer):
    id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    version = serializers.IntegerField(min_value=1)


class Preview(serializers.Serializer):
    bills = Selection(many=True, max_length=100, allow_empty=False)
    amount = serializers.DecimalField(19, 3, min_value=Decimal("0.001"), required=False)


def plan(req, bills, amount=None):
    ids = {item["id"] for item in bills}
    if len(ids) != len(bills):
        raise ValidationError("同一账单只能选择一次。")
    source = FreightBill.objects.filter(workspace=req.workspace, state="issued").in_bulk(ids)
    if len(source) != len(ids) or any(source[x["id"]].version != x["version"] for x in bills):
        raise Conflict("所选账单已变化或暂停核销，请重选。")
    if len({(x.party, x.currency, x.direction) for x in source.values()}) != 1:
        raise ValidationError("收付方向、往来单位和币种必须一致。")
    first = source[bills[0]["id"]]
    code = first.currency
    lines = list(
        BillLine.objects.filter(
            workspace=req.workspace, bill_id__in=ids, reserved=True, charge__state="invoiced"
        )
        .select_related("charge", "bill")
        .prefetch_related("charge__payments")
        .order_by("bill__due_on", "bill_id", "sequence")[:101]
    )
    if len(lines) > 100:
        raise ValidationError("一次最多核销 100 行费用，请分批选择。")
    if ids != {x.bill_id for x in lines}:
        raise Conflict("部分账单已经结清。")
    open_amounts = {
        line.charge_id: line.charge.amount
        - sum(p.amount for p in line.charge.payments.all() if not p.reversed_reason)
        for line in lines
    }
    total = sum(open_amounts.values())
    amount = total if amount is None else amount
    if amount <= 0 or amount > total or amount != cash(amount, code):
        raise ValidationError("收付金额超出余额或原币精度。")
    results = []
    remaining = amount
    for row in lines:
        charge = row.charge
        due = open_amounts[charge.pk]
        selected = min(remaining, due)
        results.append(
            dict(
                charge=charge.pk,
                version=charge.version,
                bill=row.bill.number,
                invoice=row.bill.reference,
                number=charge.number,
                shipment=row.shipment["number"],
                item=row.item,
                due_on=row.bill.due_on,
                due=formatted(due, code),
                amount=formatted(selected, code),
                balance=formatted(due - selected, code),
            )
        )
        remaining -= selected
    return dict(
        bills=bills,
        party=first.party,
        direction=first.direction,
        currency=code,
        total=formatted(total, code),
        amount=formatted(amount, code),
        remaining=formatted(total - amount, code),
        items=results,
    )


def check(req, data):
    proposal = plan(req, data["bills"], data["amount"])
    expected = [
        (r["charge"], r["version"], Decimal(r["amount"]))
        for r in proposal["items"]
        if Decimal(r["amount"])
    ]
    actual = [(r["charge"], r["version"], r["amount"]) for r in data["items"]]
    if expected != actual:
        raise Conflict("分摊与当前建议不一致，请重新核对。")

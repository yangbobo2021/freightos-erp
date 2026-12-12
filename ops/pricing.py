# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Canonical price calculation used for approval, display, and conversion."""

from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, localcontext

from rest_framework import serializers

from .models import CURRENCIES
from .movement import LABELS, Basis


class Surcharge(serializers.Serializer):
    item = serializers.CharField(max_length=100)
    party = serializers.CharField(max_length=160, allow_blank=True, default="")
    basis = serializers.ChoiceField(choices=("unit", "job", "freight"))
    currency = serializers.ChoiceField(choices=CURRENCIES)
    buy = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0"))
    sell = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0"))

    def validate(self, attrs):
        if not attrs["buy"] and not attrs["sell"]:
            raise serializers.ValidationError("收付至少一方需大于零。")
        if attrs["buy"] and not attrs.get("party"):
            raise serializers.ValidationError({"party": "请注明应付单位。"})
        attrs.setdefault("party", "")
        return attrs


def normalize_lines(raw):
    serializer = Surcharge(data=raw, many=True, max_length=30, allow_empty=True)
    serializer.is_valid(raise_exception=True)
    return list(serializer.data)


def quantity(quote):
    if quote.basis == Basis.JOB:
        return Decimal(1)
    if quote.basis == Basis.UNIT:
        return Decimal(quote.quantity)
    gross, cube = quote.weight, quote.volume
    if quote.basis != Basis.CBM and not gross:
        raise serializers.ValidationError({"weight": "该计费方式需要毛重。"})
    if quote.basis != Basis.KG and (cube is None or (not cube and quote.basis == Basis.CBM)):
        raise serializers.ValidationError({"volume": "该计费方式需要体积。"})
    with localcontext() as ctx:
        ctx.prec = 48
        if quote.basis == Basis.CBM:
            raw = cube
        elif quote.basis == Basis.KG:
            raw = gross
        elif quote.basis == Basis.WM:
            raw = max(gross / 1000, cube)
        else:
            raw = max(gross, cube * 1000000 / quote.divisor)
        return (raw / quote.increment).to_integral_value(rounding=ROUND_CEILING) * quote.increment


def extended(rate, units, minimum=0):
    total = max(Decimal(minimum), Decimal(rate) * units).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    if total >= Decimal(10) ** 14:
        raise serializers.ValidationError("单项费用超限，请核对单价和计费量。")
    return total


def entries(quote):
    base = quantity(quote)
    lines = [
        {
            "item": LABELS[quote.mode],
            "party": quote.carrier,
            "basis": "freight",
            "currency": quote.currency,
            "buy": quote.buy,
            "sell": quote.sell,
        },
        *quote.surcharges,
    ]
    for i, line in enumerate(lines):
        units = {"job": 1, "unit": quote.quantity, "freight": base}[line["basis"]]
        yield {
            "item": line["item"],
            "party": line["party"],
            "currency": line["currency"],
            "buy": extended(line["buy"], units, quote.minimum_buy if not i else 0),
            "sell": extended(line["sell"], units, quote.minimum_sell if not i else 0),
            "units": units,
        }


def breakdown(quote):
    return [
        {
            "item": r["item"],
            "currency": r["currency"],
            "units": format(r["units"], "f"),
            "sell": format(r["sell"], ".2f"),
            "buy": format(r["buy"], ".2f"),
        }
        for r in entries(quote)
    ]


def totals(quote):
    result = {}
    for line in entries(quote):
        row = result.setdefault(line["currency"], {"buy": Decimal(0), "sell": Decimal(0)})
        row["buy"] += line["buy"]
        row["sell"] += line["sell"]
        row["margin"] = row["sell"] - row["buy"]
    return {code: {key: format(n, ".2f") for key, n in row.items()} for code, row in result.items()}


def is_loss(quote):
    return any(Decimal(row["margin"]) < 0 for row in totals(quote).values())

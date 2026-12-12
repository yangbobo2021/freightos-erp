# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Canonical price calculation used for approval, display, and conversion."""

from decimal import Decimal

from rest_framework import serializers

from .models import CURRENCIES


class Surcharge(serializers.Serializer):
    item = serializers.CharField(max_length=100)
    party = serializers.CharField(max_length=160, allow_blank=True, default="")
    basis = serializers.ChoiceField(choices=("unit", "job"))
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


def entries(quote):
    lines = [
        {
            "item": "Ocean freight",
            "party": quote.carrier,
            "basis": "unit",
            "currency": quote.currency,
            "buy": quote.buy,
            "sell": quote.sell,
        },
        *quote.surcharges,
    ]
    for line in lines:
        units = quote.quantity if line["basis"] == "unit" else 1
        yield {
            "item": line["item"],
            "party": line["party"],
            "currency": line["currency"],
            "buy": Decimal(line["buy"]) * units,
            "sell": Decimal(line["sell"]) * units,
            "units": units,
        }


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

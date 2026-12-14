# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Canonical price calculation used for approval, display, and conversion."""

from datetime import date
from decimal import ROUND_CEILING, Decimal, localcontext

from rest_framework import serializers

from .localization import message as localized
from .models import CURRENCIES
from .money import digits, require_amount, rounded, unit_text
from .movement import LABELS, TARIFF_FIELDS, Basis


class Surcharge(serializers.Serializer):
    item = serializers.CharField(max_length=100)
    party = serializers.CharField(max_length=160, allow_blank=True, default="")
    basis = serializers.ChoiceField(choices=("unit", "job", "freight"))
    currency = serializers.ChoiceField(choices=CURRENCIES)
    buy = serializers.DecimalField(max_digits=13, decimal_places=3, min_value=Decimal("0"))
    sell = serializers.DecimalField(max_digits=13, decimal_places=3, min_value=Decimal("0"))

    def validate(self, attrs):
        if not attrs["buy"] and not attrs["sell"]:
            raise serializers.ValidationError("收付至少一方需大于零。")
        if attrs["buy"] and not attrs.get("party"):
            raise serializers.ValidationError({"party": "请注明应付单位。"})
        if attrs["basis"] in ("unit", "job"):
            for side in ("buy", "sell"):
                require_amount(attrs[side], attrs["currency"], positive=False)
        attrs.setdefault("party", "")
        return attrs


def normalize_rates(x):
    return dict(x, buy=unit_text(x["buy"]), sell=unit_text(x["sell"]))


def normalize_lines(raw):
    serializer = Surcharge(data=raw, many=True, max_length=30, allow_empty=True)
    serializer.is_valid(raise_exception=True)
    return [normalize_rates(x) for x in serializer.data]


class WeightBreak(serializers.Serializer):
    threshold = serializers.DecimalField(
        max_digits=13, decimal_places=3, min_value=Decimal("0.001")
    )
    buy = serializers.DecimalField(max_digits=13, decimal_places=3, min_value=Decimal("0.001"))
    sell = serializers.DecimalField(max_digits=13, decimal_places=3, min_value=Decimal("0.001"))
    higher = serializers.BooleanField(default=True)


def normalize_breaks(value):
    if not isinstance(value, list) or len(value) > 40:
        raise serializers.ValidationError("请提供不超过 40 档的重量价表。")
    normalized = []
    minimum = 0
    for i, raw in enumerate(value, 1):
        tier = WeightBreak(data=raw)
        if not tier.is_valid():
            raise serializers.ValidationError(localized("第 {0} 档需有正数起算公斤和买卖单价。", i))
        threshold = tier.validated_data["threshold"]
        if threshold <= minimum:
            raise serializers.ValidationError(localized("第 {0} 档起算公斤必须大于上一档。", i))
        normalized.append(normalize_rates(tier.data))
        minimum = threshold
    return normalized


def candidate_values(rate, facts, customer):
    return {
        **{key: getattr(rate, key) for key in (*TARIFF_FIELDS, "sell", "valid_until")},
        "quantity": int(facts["quantity"]),
        "goods": facts["goods"],
        "surcharges": rate.agreement.extras if hasattr(rate, "agreement") else [],
        "weight": Decimal(facts["weight"]) if facts.get("weight") else None,
        "volume": Decimal(facts["volume"]) if facts.get("volume") else None,
        "ready_on": date.fromisoformat(facts["ready_on"]) if facts.get("ready_on") else None,
        "customer_id": customer["id"],
    }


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


def places(quote, code):
    precision = quote.precisions or {}
    return precision.get(code, precision.get("*", digits(code)))


def extended(rate, units, minimum=0, precision=2):
    total = rounded(max(Decimal(minimum), Decimal(rate) * units), precision)
    if total >= Decimal(10) ** 14:
        raise serializers.ValidationError("单项费用超限，请核对单价和计费量。")
    return total


def rated(quote, base, side):
    """Choose each side separately. Surcharges retain the physical billing basis."""
    minimum = getattr(quote, "minimum_" + side)
    current = (base, Decimal(getattr(quote, side)), Decimal(0))
    alternatives = []
    for tier in quote.breaks:
        threshold = Decimal(tier["threshold"])
        unit = Decimal(tier[side])
        if threshold <= base:
            current = (base, unit, threshold)
        elif tier["higher"]:
            alternatives.append((threshold, unit, threshold))

    # A very distant break may exceed the ledger range even though the winner fits.
    def key(item):
        units, unit, _ = item
        value = rounded(max(units * unit, Decimal(minimum)), places(quote, quote.currency))
        return value, units

    units, unit, threshold = min([current, *alternatives], key=key)
    return {
        "units": format(units, "f"),
        "unit": unit_text(unit),
        "threshold": format(threshold, "f"),
        "higher": units > base,
        "floor": units * unit < minimum,
        "total": str(extended(unit, units, minimum, places(quote, quote.currency))),
    }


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
        scales = {}
        if i == 0 and quote.breaks:
            scales = {k: rated(quote, base, k) for k in ("buy", "sell")}
        yield {
            "rated": scales,
            "item": line["item"],
            "party": line["party"],
            "currency": line["currency"],
            "buy": Decimal(scales["buy"]["total"])
            if scales
            else extended(
                line["buy"],
                units,
                quote.minimum_buy if not i else 0,
                places(quote, line["currency"]),
            ),
            "sell": Decimal(scales["sell"]["total"])
            if scales
            else extended(
                line["sell"],
                units,
                quote.minimum_sell if not i else 0,
                places(quote, line["currency"]),
            ),
            "units": units,
        }


def breakdown(quote):
    return [
        {
            "item": r["item"],
            "currency": r["currency"],
            **({"rated": r["rated"]} if r["rated"] else {}),
            "units": format(r["units"], "f"),
            "sell": str(r["sell"]),
            "buy": str(r["buy"]),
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
    return {code: {key: str(n) for key, n in row.items()} for code, row in result.items()}


def is_loss(quote):
    return any(Decimal(row["margin"]) < 0 for row in totals(quote).values())

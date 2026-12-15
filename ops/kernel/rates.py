# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Rate one side of a freight movement on validated contractual terms."""

from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, localcontext


def rounded(value, places):
    with localcontext() as ctx:
        ctx.prec = 56
        return Decimal(value).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def measure(basis, gross, cube, divisor, increment):
    with localcontext() as ctx:
        ctx.prec = 48
        match basis:
            case "cbm":
                raw = cube
            case "kg":
                raw = gross
            case "wm":
                raw = max(gross / 1000, cube)
            case "chargeable":
                raw = max(gross, cube * 1000000 / divisor)
            case _:
                raise ValueError("Expected a weight or volume basis")
        return (raw / increment).to_integral_value(rounding=ROUND_CEILING) * increment


@dataclass(frozen=True)
class Price:
    units: Decimal
    unit: Decimal
    threshold: Decimal
    total: Decimal
    floor: bool


def choose(base, unit, minimum, tiers, side, precision):
    """Terms are sorted by threshold. Do not apply a ceiling to rejected offers."""
    current = (base, Decimal(unit), Decimal(0))
    alternatives = []
    for tier in tiers:
        threshold = Decimal(tier["threshold"])
        cost = Decimal(tier[side])
        if threshold <= base:
            current = (base, cost, threshold)
        elif tier["higher"]:
            alternatives.append((threshold, cost, threshold))

    def key(item):
        units, cost, _ = item
        return rounded(max(units * cost, minimum), precision), units

    winner = min([current, *alternatives], key=key)
    units, cost, threshold = winner
    return Price(units, cost, threshold, key(winner)[0], units * cost < minimum)

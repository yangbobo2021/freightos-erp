# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Check numeric cargo declarations shared by operating desks and the portal."""

from decimal import ROUND_HALF_UP, Decimal, localcontext
from math import prod

from rest_framework.exceptions import ValidationError

LOWEST_C = Decimal("-273.15")


def check_temperature(low, high):
    for key, bound in (("temp_min", low), ("temp_max", high)):
        if bound is not None and bound < LOWEST_C:
            raise ValidationError({key: "摄氏温度不能低于 −273.15 °C。"})


def measured_volume(dims, packages, stated):
    # Multiply before rounding, including for sub-litre packages.
    with localcontext() as ctx:
        ctx.prec = 50
        raw = prod(dims) * packages / Decimal(1000000)
        volume = raw.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    if volume >= Decimal(10) ** 8:
        raise ValidationError("体积超出范围。")
    if stated is not None and volume != stated:
        raise ValidationError({"volume": "给出的体积与尺寸计算结果不一致。"})
    return volume

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Validate supplied GS1 keys without allocating a company prefix or issuing a code."""

from ..boards.freight import ensure


def identifier(value, length, kind):
    ensure(
        len(value) == length and value.isascii() and value.isdecimal(),
        f"{kind} 需要 {length} 位数字。",
    )
    total = sum(int(n) * (3 if i % 2 == 0 else 1) for i, n in enumerate(value[-2::-1]))
    ensure((-total) % 10 == int(value[-1]), f"{kind} 校验位不符。")
    return value


def check_plate(plate):
    if plate.startswith("(00)"):
        identifier(plate[4:], 18, "SSCC")

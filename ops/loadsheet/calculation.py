# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Normalize explicit units, check declared totals and keep the original line references."""

import hashlib
import json
import re
from decimal import ROUND_HALF_UP, Decimal, localcontext
from unicodedata import normalize

from .headings import (
    DIMENSIONS,
    FACTORS,
    MAX_ROWS,
    NUMBERS,
    SUBTOTALS,
    TOTALS,
    UNIT,
    allowed,
    compact,
)

KEYS = ("packages", "weight", "volume")
REQUIRED = ("goods", "package_type", "country", "unit", *KEYS)
CEILING = {"packages": 2147483647, "weight": 9999999999, "net": 9999999999, "volume": 99999999}
MEASURE = re.compile(
    r"([0-9]{1,14}(?:\.[0-9]{1,12})?|\.[0-9]{1,12})\s*([A-Za-z0-9. 立方米公分厘毫英尺寸斤磅千克]+)?"
)
PACKAGES = re.compile(
    r"([0-9]{1,10})(?:\.0+)?\s*(?:包|件|箱|ctns?|pkgs?|cartons?|boxes|packages?)?", re.I
)
SCALE = Decimal(".001")


def quantity(text, key, unit, each, count):
    text = normalize("NFKC", text).strip()
    if key == "packages":
        match = PACKAGES.fullmatch(text)
        if not match:
            raise ValueError("number")
        n = int(match[1])
        if not 0 < n <= CEILING[key]:
            raise ValueError("range")
        return n
    match = MEASURE.fullmatch(text)
    if not match:
        raise ValueError("number")
    if match[2]:
        given = UNIT.get(compact(match[2]))
        if not given or (unit and given != unit):
            raise ValueError("unit")
        unit = given
    if not allowed(key, unit):
        raise ValueError("unit")
    value = Decimal(match[1]) * FACTORS[unit]
    if key in DIMENSIONS:
        if value <= 0 or value >= 1000000 or value != value.quantize(Decimal(".01")):
            raise ValueError("dimension")
        return format(value, ".2f")
    if each:
        if not count:
            raise ValueError("missing")
        value *= count
    v = value.quantize(SCALE, rounding=ROUND_HALF_UP)
    if (not v and key != "volume") or v > CEILING[key]:
        raise ValueError("range")
    return str(v)


def summarize(table):
    with localcontext() as ctx:
        ctx.prec = 60
        return calculate(**table)


def looks_like_rollup(rows, specs, raw):
    # Unknown total labels and bare numeric footers must never turn into chargeable goods.
    if len(rows) < 2 or any(
        raw.get(k)
        for k in ("sku", "serial", "lot", "marks", "country", "package_type", "unit", *DIMENSIONS)
    ):
        return False
    if raw.get("goods") and not compact(raw["goods"]).startswith(
        ("total", "合计", "总计", "總計", "grandtotal")
    ):
        return False
    try:
        packages = quantity(raw["packages"], "packages", "", False, None)
    except ValueError:
        return False
    if sum(d["values"].get("packages", 0) for d in rows) != packages:
        return False
    for key in ("weight", "net", "volume"):
        if raw.get(key) and all(key in d["values"] for d in rows):
            try:
                total = quantity(raw[key], key, specs[key]["unit"], False, None)
            except ValueError:
                continue
            if sum(Decimal(d["values"][key]) for d in rows) == Decimal(total):
                return True
    return False


def calculate(sheet, header, columns, rows, issues, checksum):
    problems = []
    problem_count = 0

    def issue(row, key, code):
        nonlocal problem_count
        problem_count += 1
        if len(problems) < 100:
            problems.append(dict(row=row, key=key, code=code))

    for args in issues:
        issue(*args)
    specs = {}
    for col in columns:
        key = col["key"]
        if key in specs:
            issue(header, key, "duplicate")
        specs[key] = col
        if col["unit"] == "?":
            issue(header, key, "unit")

    details = []
    reported = {}
    total_row = None
    reported_raw = {}
    for number, row, unsafe in rows:
        if unsafe:
            issue(number, "", "formula")
        labels = set(map(compact, row))
        if labels & SUBTOTALS:
            issue(number, "", "subtotal")
            continue
        is_total = bool(labels & TOTALS)
        if total_row:
            issue(number, "", "multiple" if is_total else "trailing")
            continue
        raw = {key: row[c["index"]] if c["index"] < len(row) else "" for key, c in specs.items()}
        if not is_total and looks_like_rollup(details, specs, raw):
            issue(number, "", "unlabelled")
            is_total = True
        values = {}
        cells = {k: v for k, v in raw.items() if v and (not is_total or compact(v) not in TOTALS)}
        if not cells:
            issue(number, "", "missing")
        for key in (*NUMBERS, *DIMENSIONS):
            if key not in cells:
                if not is_total and (key == "packages" or key in specs and key == "weight"):
                    issue(number, key, "missing")
                continue
            col = specs[key]
            if is_total and key in DIMENSIONS:
                issue(number, key, "dimension")
                continue
            try:
                values[key] = quantity(
                    cells[key],
                    key,
                    col["unit"],
                    col["each"] and not is_total,
                    values.get("packages"),
                )
            except ValueError as err:
                issue(number, key, str(err))
        if is_total:
            total_row = number
            reported = values
            reported_raw = raw
            if not reported:
                issue(number, "", "missing")
            continue
        if len(details) >= MAX_ROWS:
            issue(number, "", "limit")
            break
        if (
            "net" in values
            and "weight" in values
            and Decimal(values["net"]) > Decimal(values["weight"])
        ):
            issue(number, "net", "gross")
        cube = None
        if any(k in cells for k in DIMENSIONS):
            if all(k in values for k in (*DIMENSIONS, "packages")):
                l_cm, w_cm, h_cm = (Decimal(values[k]) for k in DIMENSIONS)
                v = (l_cm * w_cm * h_cm * values["packages"] / Decimal(1000000)).quantize(
                    SCALE, rounding=ROUND_HALF_UP
                )
                if v > CEILING["volume"]:
                    issue(number, "volume", "range")
                else:
                    cube = str(v)
                    if values.setdefault("volume", cube) != cube:
                        issue(number, "volume", "cube")
            else:
                issue(number, "volume", "dimensions")
        if "volume" in specs and "volume" not in cells and cube is None:
            issue(number, "volume", "missing")
        for key, text in cells.items():
            if key not in (*DIMENSIONS, *NUMBERS):
                values[key] = text
        details.append(dict(row=number, raw=raw, values=values, cube=cube))
    if not details:
        issue(header, "", "empty")
    totals = {}
    for key in NUMBERS:
        present = [line["values"][key] for line in details if key in line["values"]]
        if present and len(present) == len(details):
            amount = sum(Decimal(v) for v in present)
            if amount > CEILING[key]:
                issue(header, key, "range")
            else:
                totals[key] = int(amount) if key == "packages" else format(amount, ".3f")
        elif present:
            issue(header, key, "incomplete")
        if key in reported and totals.get(key) != reported[key]:
            issue(total_row, key, "total")
    missing = [
        key for key in REQUIRED if not details or any(key not in line["values"] for line in details)
    ]
    result = dict(
        algorithm=1,
        reported_raw=reported_raw,
        sheet=sheet,
        header=header,
        checksum=checksum,
        columns=columns,
        lines=details,
        count=len(details),
        first=details[0]["row"] if details else None,
        last=details[-1]["row"] if details else None,
        totals=totals,
        reported=reported,
        total_row=total_row,
        problems=problems,
        problem_count=problem_count,
        missing=missing,
        usable=not problems,
    )
    encoded = json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return dict(**result, digest=hashlib.sha256(encoded).hexdigest())


def summary(result):
    return {k: v for k, v in result.items() if k not in ("lines", "columns", "reported_raw")}


def suggestions(result):
    if not result.get("usable"):
        return {}
    return {k: str(v) for k, v in result["totals"].items() if k in KEYS}

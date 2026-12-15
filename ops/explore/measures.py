# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Calculated fields and aggregate frames preserve precision and separate unlike units."""

from collections import defaultdict
from decimal import Decimal, localcontext

from ..actions.definition import check_keys
from ..semantics.fields import scalar
from .expressions import absent, invalid
from .financial import ratio

DYNAMIC = ("currency", "actual_currency", "currency/basis", "charge.currency")
OPERATIONS = ("count", "sum", "avg", "min", "max", "distinct", "missing", "present", "rate")


def keys(meta):
    unit = meta["unit"]
    if unit not in DYNAMIC:
        return []
    root, _, _ = meta["key"].rpartition(".")
    return [(root + "." if root else "") + k for k in unit.split("/")]


def make(node, item):
    check_keys(item, ("key", "title", "op", "left", "right"))
    key = item.get("key")
    name = item.get("title")
    op = item.get("op")
    if (
        not isinstance(key, str)
        or not key.startswith("calc_")
        or not key.isidentifier()
        or key in node.meta
        or len(key) > 60
        or not isinstance(name, str)
        or not 1 <= len(name.strip()) <= 90
        or op not in ("add", "subtract", "ratio", "change_pct", "multiply")
    ):
        raise invalid("calculation")
    a, b = (node.field(item.get(k)) for k in ("left", "right"))
    if any(f["type"] not in ("decimal", "integer") for f in (a, b)):
        raise invalid(key)
    if op == "multiply":
        if a["unit"] and b["unit"] not in ("", "piece", "unit", "package", "slot"):
            raise invalid(key)
    elif a["unit"] != b["unit"]:
        raise invalid(key)
    for f in (*keys(a), *keys(b)):
        node.field(f)
    unit = "%" if op in ("ratio", "change_pct") else a["unit"] or b["unit"]
    info = dict(
        key=key,
        title=[name, name],
        type="decimal",
        unit=unit,
        computed=True,
        time="",
        relation=None,
        choices=[],
        source=op + "(" + a["key"] + "," + b["key"] + ")",
        units=keys(a) or keys(b),
    )
    node.meta[key] = info

    def calculate(scope, rows):
        for row in rows.values():
            v = row.values
            x, y = v.get(a["key"]), v.get(b["key"])
            if x is None or y is None:
                row.unknown[key] = "计算缺少依据|Missing operand"
                continue
            if op != "multiply" and (
                any(absent(v.get(k)) for k in keys(a) + keys(b))
                or [v.get(k) for k in keys(a)] != [v.get(k) for k in keys(b)]
            ):
                row.unknown[key] = "计量口径不一致|Incomparable units"
                continue
            x, y = Decimal(x), Decimal(y)
            if op in ("ratio", "change_pct"):
                result = ratio(x if op == "ratio" else x - y, y)
                if result is None:
                    row.unknown[key] = "基数须大于零|Requires positive denominator"
            else:
                result = {"subtract": x - y, "add": x + y, "multiply": x * y}[op]
            v[key] = result

    node.pre.append(calculate)


def prepare(node, raw):
    if (
        not isinstance(raw, list)
        or len(raw) > 16
        or not all(isinstance(k, str) for k in raw)
        or len(raw) != len(set(raw))
    ):
        raise invalid("metrics")
    output = []
    for key in dict.fromkeys(["count", *raw]):
        op, _, field = key.partition(":")
        if op not in OPERATIONS or op == "count" and key != "count":
            raise invalid(key)
        if op == "count":
            output.append((key, op, None, []))
            continue
        meta = node.field(field)
        if (
            op in ("avg", "sum", "max", "min")
            and meta["type"] not in ("integer", "decimal")
            or op == "sum"
            and meta["unit"] == "%"
            or op == "rate"
            and meta["type"] != "boolean"
            or op == "distinct"
            and meta["type"] == "json"
        ):
            raise invalid(key)
        units = (
            meta.get("units", keys(meta))
            if op in ("sum", "avg", "min", "max") and meta["unit"] != "%"
            else []
        )
        for unit in units:
            node.field(unit)
        output.append((key, op, meta, units))
    return output


def summary(rows, measures):
    results = {}
    for name, op, meta, keys_ in measures:
        if op == "count":
            results[name] = [dict(value=len(rows), unit="", n=len(rows), missing=0)]
            continue
        key = meta["key"]
        buckets = defaultdict(list)
        for row in rows:
            v = row.values
            unit = "/".join(str(v.get(k) or "?") for k in keys_) if keys_ else meta["unit"]
            buckets[unit].append(v.get(key))
        results[name] = []
        for unit, values in sorted(buckets.items()):
            data = [x for x in values if not absent(x)]
            n = len(data)
            missing = len(values) - n
            if op in ("distinct", "missing", "present"):
                unit = ""
                value = {
                    "distinct": lambda: len(set(data)),
                    "missing": lambda: missing,
                    "present": lambda: n,
                }[op]()
            elif not n or "?" in unit:
                value = None
            elif op == "rate":
                value = ratio(Decimal(sum(data)), n)
                unit = "%"
            elif op == "avg":
                with localcontext() as ctx:
                    ctx.prec = 30
                    value = sum(data, Decimal(0)) / n
            else:
                value = {"min": min, "max": max, "sum": sum}[op](data)
            results[name].append(dict(value=scalar(value), unit=unit, n=n, missing=missing))
    return results

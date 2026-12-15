# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Compile typed conditions before touching any rows, including on an empty scope."""

import operator
import re
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..actions.definition import check_keys
from ..localization import message as localized

COMPARE = {
    "eq": operator.eq,
    "ne": operator.ne,
    "gte": operator.ge,
    "gt": operator.gt,
    "lt": operator.lt,
    "lte": operator.le,
}
NUMBER = re.compile(r"-?\d{1,24}(?:\.\d{1,18})?")
STRING = ("contains", "starts", "ends")
IS = ("present", "missing", "this_year", "this_month", "today")
ORDER = ("decimal", "integer", "date", "instant")
UNSET = "未记录|Not recorded"


def invalid(key=""):
    return ValidationError(
        localized("无法使用查询条件或字段 {0}，请核对权限、类型和取值。", str(key)[:90])
    )


def absent(value):
    return value is None or value == "" or value == {} or value == []


def instant(raw, end=False):
    if not isinstance(raw, str):
        raise invalid("date")
    try:
        if len(raw) == 10:
            return timezone.make_aware(
                datetime.combine(date.fromisoformat(raw), time.max if end else time.min)
            )
        d = datetime.fromisoformat(raw)
        if timezone.is_aware(d):
            return d
    except (ValueError, OverflowError):
        pass
    raise invalid("date")


def cast(meta, raw):
    fmt = meta["type"]
    key = meta["key"]
    if isinstance(raw, (list, dict)) or raw is None or type(raw) is bool and fmt != "boolean":
        raise invalid(key)
    text = str(raw)
    if not text or len(text) > 1200:
        raise invalid(key)
    try:
        if fmt == "date":
            return date.fromisoformat(text)
        if fmt == "instant":
            return instant(text)
        if fmt == "decimal" and NUMBER.fullmatch(text):
            return Decimal(text)
        if fmt in ("integer", "reference") and re.fullmatch(r"-?\d{1,20}", text):
            return int(text)
        if fmt == "boolean" and text.lower() in ("true", "false"):
            return text.lower() == "true"
        if fmt == "text" and isinstance(raw, str):
            if not meta["choices"] or text.casefold() in (v.casefold() for v in meta["choices"]):
                return text.casefold()
    except (ValueError, InvalidOperation, OverflowError):
        pass
    raise invalid(key)


def fold(values, any_of):
    missing = False
    for v in values:
        if v is any_of:
            return v
        if v is None:
            missing = True
    return None if missing else not any_of


def invert(value):
    return None if value is None else not value


def condition(node, expr):
    check_keys(expr, ("field", "op", "value"))
    key = expr.get("field")
    meta = node.field(key)
    op = expr.get("op")
    fmt = meta["type"]
    if not isinstance(op, str) or op not in (*COMPARE, "between", "in", *IS, *STRING):
        raise invalid(key)
    if ("value" in expr) == (op in IS):
        raise invalid(key)
    if op in ("present", "missing"):

        def test(row):
            if key in row.unknown:
                return None
            return absent(row.values.get(key)) == (op == "missing")

        return test
    if (
        fmt == "json"
        or op in ("lt", "lte", "gt", "gte", "between")
        and fmt not in ORDER
        or op in STRING
        and fmt != "text"
    ):
        raise invalid(key)
    raw = expr.get("value")
    if op in ("in", "between"):
        if not isinstance(raw, list) or not 1 <= len(raw) <= 100:
            raise invalid(key)
        right = [cast(meta, item) for item in raw]
        if op == "between" and (len(right) != 2 or right[0] > right[1]):
            raise invalid(key)
    elif op in IS:
        if fmt not in ("date", "instant"):
            raise invalid(key)
    else:
        right = cast({**meta, "choices": ()} if op in STRING else meta, raw)

    def test(row):
        v = row.values.get(key)
        if absent(v):
            row.missing(key)
            return None
        if op in IS:
            day = timezone.localdate(v) if fmt == "instant" else v
            return {
                "today": day == node.today,
                "this_month": (day.year, day.month) == (node.today.year, node.today.month),
                "this_year": day.year == node.today.year,
            }[op]
        if fmt == "text":
            v = v.casefold()
        if op == "between":
            return right[0] <= v <= right[1]
        if op == "in":
            return v in right
        if op == "contains":
            return right in v
        if op == "starts":
            return v.startswith(right)
        if op == "ends":
            return v.endswith(right)
        return COMPARE[op](v, right)

    return test


def predicate(node, expr, depth=0):
    if depth > 7 or not isinstance(expr, dict) or not expr or len(expr) > 4:
        raise invalid("where")
    for gate in ("all", "any"):
        if gate in expr:
            check_keys(expr, (gate,))
            items = expr[gate]
            if not isinstance(items, list) or not 1 <= len(items) <= 60:
                raise invalid(gate)
            tests = [predicate(node, x, depth + 1) for x in items]
            return lambda row: fold((test(row) for test in tests), gate == "any")
    if "not" in expr:
        check_keys(expr, ("not",))
        fn = predicate(node, expr["not"], depth + 1)
        return lambda row: invert(fn(row))
    if "field" in expr:
        return condition(node, expr)
    if "related" in expr:
        return node.exists(expr, depth)
    if "text" in expr:
        check_keys(expr, ("text",))
        return node.search(expr["text"])
    if "event" in expr or "changed" in expr:
        return node.event(expr)
    raise invalid("where")

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Currency precision and exact, conserving allocations shared by all posting sources."""

from decimal import ROUND_HALF_UP, Decimal, localcontext
from fractions import Fraction
from itertools import groupby
from operator import itemgetter

from django.db import connections
from django.db.models import Sum
from rest_framework.exceptions import ValidationError

from .localization import message as localized
from .regions import master_data


def digits(code):
    info = master_data()["currencies"].get(code)
    if not info:
        raise ValidationError("请核对币种。")
    return info["precision"]


def rounded(value, places):
    with localcontext() as ctx:
        ctx.prec = 56
        return Decimal(value).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def cash(value, code):
    return rounded(value, digits(code))


def formatted(value, code, places=None):
    # Preserve historical balances recorded at a finer precision until they are settled.
    n = Decimal(value)
    precision = digits(code) if places is None else places
    if not n.is_finite():
        raise ValidationError("金额超出可登记范围。")
    # Split the exact decimal text instead of quantizing and comparing. Keep
    # significant legacy fractions and any sign, including a signed zero.
    whole, _, fraction = format(n, "f").partition(".")
    fraction = fraction.rstrip("0").ljust(precision, "0")
    return whole + "." + fraction if fraction else whole


def totals_by(query, field, *groups):
    """Aggregate stored monetary lines. SQLite SUM can introduce float drift."""
    ordered = query.order_by(*groups)
    if connections[query.db].vendor == "postgresql":
        yield from ordered.values(*groups).annotate(total=Sum(field)).iterator()
        return
    values = ordered.values(*groups, field).iterator()
    for _, entries in groupby(values, key=itemgetter(*groups)):
        first = next(entries)
        total = sum((r[field] for r in entries), first[field])
        yield {**{k: first[k] for k in groups}, "total": total}


def unit_text(value):
    value = Decimal(value)
    return format(value, ".2f" if value == rounded(value, 2) else ".3f")


def require_amount(value, code, *, positive=True):
    amount = Decimal(value)
    if not amount.is_finite() or abs(amount) >= Decimal(10) ** 14:
        raise ValidationError("金额超出可登记范围。")
    if positive and amount <= 0:
        raise ValidationError("金额须大于零。")
    result = cash(amount, code)
    if amount != result:
        raise ValidationError(localized("{0} 金额最多保留 {1} 位小数。", code, digits(code)))
    return result


def distribute(value, weights, code):
    return apportion(require_amount(value, code, positive=False), weights, digits(code))


def apportion(amount, weights, places):
    """Conserve quantities in the specified precision, including costs and shared road distance."""
    amount = Decimal(amount)
    if amount != rounded(amount, places):
        raise ValidationError("请先核对计量精度。")
    basis = [Fraction(w) for w in weights]
    total = sum(basis)
    if total <= 0 or any(w < 0 for w in basis):
        raise ValidationError("分摊权重应非负且合计大于零。")
    units = int(abs(amount).scaleb(places))
    parts = [w * units / total for w in basis]
    whole = [int(x) for x in parts]
    order = sorted(range(len(parts)), key=lambda i: parts[i] - whole[i], reverse=True)
    for i in order[: units - sum(whole)]:
        whole[i] += 1
    sign = -1 if amount < 0 else 1
    return [Decimal(sign * x).scaleb(-places) for x in whole]


class AmountOutput:
    """Emit the currency scale even when database storage uses a wider column."""

    def to_representation(self, obj):
        data = super().to_representation(obj)
        code = getattr(obj, "currency", None) or obj.charge.currency
        data["amount"] = formatted(obj.amount, code)
        return data

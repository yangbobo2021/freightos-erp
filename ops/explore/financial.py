# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Actual margin and destination variance are derived from the same lines as the P&L."""

from collections import defaultdict
from decimal import Decimal, localcontext
from types import SimpleNamespace

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..actions.definition import check_keys
from ..metrics.charges import billed_lines
from ..metrics.profit import PROFIT, job_values
from ..metrics.valuation import Valuation
from ..models import Charge, Stage
from ..money import digits, formatted
from ..semantics.indicators import MONEY

ZERO = Decimal("0")
UNKNOWN = "未分类应付|Unclassified payable"
NO_DEST = "没有目的地应付|No destination payable"
NO_BASE = "缺原应付预估|Missing original AP estimate"
OPEN = "费用尚未全部开账|Unbilled charges"
UNPAIRED = "缺有效收入或成本|Missing effective revenue or cost"
FX = "跨币种缺指定折算表|Mixed currencies without a rate sheet"
RATE = "所选汇率表覆盖不全|Incomplete exchange coverage"
CANCELLED = "单票已取消|Cancelled shipment"


def choices(req, params):
    check_keys(params, ("valuation_on",))
    return Valuation(
        req, SimpleNamespace(report=PROFIT, today=timezone.localdate()), params
    ).metadata()


def valuation(req, params):
    if params is None:
        return
    check_keys(params, ("sheet", "currency", "valuation_on"))
    if not all(
        isinstance(params.get(k), str) and params.get(k) for k in ("currency", "valuation_on")
    ) or not params.get("sheet"):
        raise ValidationError("统一计价须指定汇率表、币种及估值日。")
    digits(params["currency"])
    return Valuation(req, SimpleNamespace(report=PROFIT, today=timezone.localdate()), params)


class Original:
    sheet = None

    def __init__(self, code):
        self.target = code

    def amount(self, x, code):
        if self.target != code:
            raise ValidationError("请逐币种核对金额。")
        return x


def ratio(numerator, denominator):
    if denominator <= ZERO:
        return None
    with localcontext() as ctx:
        ctx.prec = 60
        return 100 * numerator / denominator


def totals(row, lines, fx):
    def missing(keys, reason):
        for key in keys:
            row.unknown[key] = reason
            row.values[key] = None

    if row.values["stage"] == Stage.CANCELLED:
        return missing(MONEY, CANCELLED)
    if not lines:
        return missing(MONEY, UNPAIRED)
    units = {c.currency for c, _ in lines}
    if len(units) != 1 and fx is None:
        return missing(MONEY, FX)
    money = fx or Original(next(iter(units)))
    parts = job_values(lines, None, money)
    if fx and fx.take_missing():
        return missing(MONEY, RATE)
    actual = parts["billed_profit"]
    revenue = parts["billed_revenue"]
    row.values.update(
        actual_currency=money.target,
        actual_revenue=revenue,
        actual_cost=parts["billed_cost"],
        actual_profit=actual,
        margin_pct=ratio(actual, revenue),
    )
    if any(c.state == "estimated" for c, _ in lines):
        missing(("actual_profit", "margin_pct"), OPEN)
    elif len({c.direction for c, _ in lines}) != 2 or revenue <= ZERO:
        missing(("actual_profit", "margin_pct"), UNPAIRED)
    payable = [(c, tax) for c, tax in lines if c.direction == "AP"]
    destination = [(c, tax) for c, tax in payable if c.cost_stage == "destination"]
    group = ("destination_cost", "destination_estimate", "destination_overrun_pct")
    if any(c.cost_stage == "unclassified" for c, _ in payable):
        return missing(group, UNKNOWN)
    if not destination:
        return missing(group, NO_DEST)
    if any(c.state == "estimated" for c, _ in destination):
        return missing(group, OPEN)
    cost = sum(
        (
            money.amount(c.amount, c.currency) - money.amount(tax, c.currency)
            for c, tax in destination
        ),
        ZERO,
    )
    row.values["destination_cost"] = cost
    if any(c.estimate is None or c.estimate <= ZERO for c, _ in destination):
        return missing(group[1:], NO_BASE)
    estimate = sum((money.amount(c.estimate, c.currency) for c, _ in destination), ZERO)
    if not estimate:
        return missing(group[1:], NO_BASE)
    row.values.update(
        destination_estimate=estimate, destination_overrun_pct=ratio(cost - estimate, estimate)
    )


def amounts(req, rows, fx):
    charges = Charge.objects.filter(
        workspace=req.workspace, shipment_id__in=rows, pass_through=False
    ).exclude(state="void")
    lines = defaultdict(list)
    for c, tax, _ in billed_lines(charges):
        lines[c.shipment_id].append((c, tax))
        row = rows[c.shipment_id]
        row.source(
            "charges",
            c.pk,
            c.number,
            currency=c.currency,
            amount=formatted(c.amount, c.currency),
            tax=formatted(tax, c.currency),
            estimate=formatted(c.estimate, c.currency) if c.estimate is not None else None,
            stage=c.cost_stage,
            side=c.direction,
        )
        if c.bill_id:
            row.source("bills", c.bill_id, c.bill_ref)
    for pk, row in rows.items():
        totals(row, lines[pk], fx)

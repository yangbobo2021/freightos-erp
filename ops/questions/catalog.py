# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Run a specific authorized measure without guessing intent from translated labels."""

from datetime import timedelta

from rest_framework.exceptions import PermissionDenied, ValidationError

from ..metrics.views import visible
from ..report_read import consistent_read
from .analytics import render
from .context import Question

CHOICE = frozenset(("report", "metric", "group", "by", "period"))
DATES = frozenset(("from_on", "through"))


def window(q, data, prior):
    day = q.day
    month = day.replace(day=1)
    yesterday_month = month - timedelta(days=1)
    periods = {
        "today": (day, day),
        "week": (day - timedelta(days=day.weekday()), day),
        "month": (month, day),
        "previous": (yesterday_month.replace(day=1), yesterday_month),
        "rolling": (day - timedelta(days=29), day),
        "ahead": (day, day + timedelta(days=29)),
    }
    name = data["period"]
    if name == "range":
        return {key: data[key] for key in DATES}
    if name == "keep" and prior and DATES <= prior.keys():
        return {key: prior[key] for key in DATES}
    if name not in periods:
        raise ValidationError(q.t("请重新选择统计期间。", "Choose the reporting period again."))
    start, end = periods[name]
    return dict(from_on=str(start), through=str(end))


def invalid(q):
    return ValidationError(
        q.t(
            "请重新选择报表、指标、日期口径和分组。",
            "Choose the report, measure, date basis and group again.",
        )
    )


def select(q, choices, data):
    if not isinstance(data, dict):
        raise invalid(q)
    keys = CHOICE | DATES if data.get("period") == "range" else CHOICE
    if data.keys() != keys or any(
        not isinstance(v, str) or not 0 < len(v) <= 64 for v in data.values()
    ):
        raise invalid(q)
    report = choices.get(data["report"])
    if report is None:
        raise PermissionDenied(
            q.t("当前岗位不可查看该指标。", "This measure is not available to this role.")
        )
    if (
        data["metric"] not in {m.key for m in report.measures}
        or data["by"] not in report.dates
        or data["group"] not in report.dimensions
    ):
        raise invalid(q)
    prior = q.prior.get("query", {})
    filters = {k: v for k, v in prior.items() if k.startswith("f_")}
    if (
        (q.prior and not prior)
        or q.req.data.get("shipment")
        or (prior.get("currency") and not report.financial)
        or any(k[2:] not in report.dimensions for k in filters)
    ):
        raise ValidationError(
            q.t(
                "当前范围无法用于该指标，请改选或从本机构全部记录开始。",
                "These filters cannot be retained. Choose another measure or start from all office records.",
            )
        )
    params = {**filters, **window(q, data, prior)}
    for k in ("q", "sort", "currency", "valuation_on", "sheet"):
        if prior.get(k):
            params[k] = prior[k]
    if data["period"] == "keep" and prior.get("grain"):
        params["grain"] = prior["grain"]
    params.update({k: data[k] for k in CHOICE if k != "period"})
    return report, params


@consistent_read
def choose(req):
    q = Question(req, "", req.data.get("lang") == "en")
    choices = visible(req)
    if (
        req.data.keys() - {"mode", "purpose", "lang", "selection", "context"}
        or req.data.get("mode", "local") != "local"
    ):
        raise invalid(q)
    report, params = select(q, choices, req.data.get("selection"))
    return render(
        q,
        report,
        params["metric"],
        params["group"],
        q.prior.get("query"),
        "",
        "local",
        params=params,
    )

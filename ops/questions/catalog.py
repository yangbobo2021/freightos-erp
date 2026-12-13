# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Run a specific authorized measure without guessing intent from translated labels."""

import re
from datetime import timedelta
from unicodedata import normalize

from rest_framework.exceptions import PermissionDenied, ValidationError

from ..boards.forms import pair
from ..metrics.definitions import DIMENSIONS
from ..metrics.views import REPORTS, visible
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
    return execute(q, choices, req.data.get("selection"))


def execute(q, choices, selection):
    report, params = select(q, choices, selection)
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


def folded(text):
    return " ".join(normalize("NFKC", text).casefold().split())


def aliases(title):
    return {folded(t) for t in pair(title)}


OFFICE_HEADINGS = {name for r in REPORTS for name in aliases(r.title)}
NAMED = re.compile(r"""(?:指标|measure|metric)\s*["“「]([^"”」]{1,150})["”」]""")
LABEL = re.compile(r"(分组:|按|改按|group by |by |日期口径:|date basis:)\s*(.{1,100})")


def named(q, text):
    """Resolve exact captions before treating 'booked by' as general free text."""
    value = folded(text).rstrip("?.。")
    if len(value) > 300:
        return
    prior = q.prior.get("query") or {}
    if prior and (axis := LABEL.fullmatch(value)):
        choices = visible(q.req)
        report = choices.get(prior["report"])
        if not report:
            raise invalid(q)
        operator, title = axis.groups()
        axes = []
        if operator not in {"日期口径:", "date basis:"}:
            axes.extend(
                ("group", key) for key in report.dimensions if title in aliases(DIMENSIONS[key])
            )
        if operator not in {"分组:", "group by "}:
            axes.extend(("by", key) for key, name in report.dates.items() if title in aliases(name))
        if len(axes) > 1:
            return q.result(
                q.t(
                    "这里有两个同名口径。要按它分组，还是用作统计日期？",
                    "Use this label as a group or as the date basis?",
                ),
                q.t("选择用途", "Choose a purpose"),
                scope=q.prior,
                options=[
                    q.t("分组：" + pair(DIMENSIONS[k])[0], "Group by " + pair(DIMENSIONS[k])[1])
                    if field == "group"
                    else q.t(
                        "日期口径：" + pair(report.dates[k])[0],
                        "Date basis: " + pair(report.dates[k])[1],
                    )
                    for field, k in axes
                ],
            )
        if axes:
            field, key = axes[0]
            selection = selection_for(report, prior["metric"], prior)
            selection[field] = key
            return execute(q, choices, selection)
        if operator not in {"按", "改按", "by ", "group by "}:
            raise invalid(q)
    if needle := NAMED.fullmatch(value):
        heading, title = "", needle[1]
    elif (split := re.fullmatch(r"([^:·]+?)\s*[:·]\s*(.+)", value)) and split[1] in OFFICE_HEADINGS:
        heading, title = split.groups()
    else:
        return
    choices = visible(q.req)
    matches = [
        (report, m)
        for report in choices.values()
        if not heading or heading in aliases(report.title)
        for m in report.measures
        if title in aliases(m.title)
    ]
    if not matches:
        raise invalid(q)
    if len(matches) > 1:
        return q.result(
            q.t(
                "多个报表都有这个指标。请选择业务口径。",
                "More than one report has this measure. Choose a definition.",
            ),
            q.t("同名指标", "Matching measures"),
            scope=q.prior or None,
            options=[
                pair(r.title)[int(q.en)] + " · " + pair(m.title)[int(q.en)] for r, m in matches
            ],
        )
    report, m = matches[0]
    return execute(q, choices, selection_for(report, m.key, prior))


def selection_for(report, metric, prior):
    return dict(
        report=report.key,
        metric=metric,
        period="keep" if DATES <= prior.keys() else ("ahead" if report.future else "month"),
        by=prior["by"]
        if prior.get("report") == report.key and prior.get("by")
        else next(iter(report.dates)),
        group=prior["group"] if prior.get("group") in report.dimensions else report.group,
    )

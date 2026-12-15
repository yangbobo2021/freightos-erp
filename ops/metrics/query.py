# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Validate a report request once. Use the same scope for charts, drill-through and downloads."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from itertools import islice
from typing import TYPE_CHECKING

from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from .definitions import Measure, Report

if TYPE_CHECKING:
    from .valuation import Valuation

MONEY_KEYS = {"currency", "sheet", "valuation_on"}
Q_KEYS = (
    "from_on",
    "through",
    "by",
    "grain",
    "metric",
    "group",
    "q",
    "report",
    "sort",
    "slice",
    "segment",
    "include",
    "concept",
)
TRANSPORT_KEYS = {
    "page",
    "limit",
    "group_page",
    "group_limit",
    "export",
    "digest",
    "lang",
    "format",
    "meta",
}


def chunks(source, size=300):
    rows = iter(source)
    while batch := list(islice(rows, size)):
        yield batch


def instant(d):
    return timezone.make_aware(datetime.combine(d, time.min))


def label(params, key, options, default):
    return serializers.ChoiceField(choices=tuple(options)).run_validation(params.get(key, default))


def bounded(params, key, limit=200):
    return serializers.CharField(
        max_length=limit, required=False, allow_blank=True, trim_whitespace=False
    ).run_validation(params.get(key, ""))


def spans(start, end, grain):
    while start <= end:
        if grain == "day":
            last = start
        elif grain == "week":
            last = start + timedelta(days=6 - start.weekday())
        else:
            first = start.replace(day=28) + timedelta(days=4)
            last = first.replace(day=1) - timedelta(days=1)
        yield start, min(end, last)
        start = last + timedelta(days=1)


@dataclass(slots=True)
class Query:
    report: Report
    start: date
    end: date
    by: str
    metric: Measure
    group: str
    grain: str
    q: str
    sort: str
    filters: dict
    segment: str
    slice: str
    include: str
    today: date
    money: "Valuation | None" = None
    reader: tuple = ()
    cohort: frozenset | None = None
    concept: dict | None = None

    @property
    def duration(self):
        return self.end - self.start + timedelta(days=1)

    @property
    def previous(self):
        return self.start - self.duration

    def scope(self):
        return dict(
            report=self.report.key,
            from_on=str(self.start),
            through=str(self.end),
            by=self.by,
            metric=self.metric.key,
            group=self.group,
            grain=self.grain,
            q=self.q,
            sort=self.sort,
            **(self.money.scope() if self.money else {}),
            **(dict(concept=self.concept["token"]) if self.concept else {}),
            **{"f_" + k: v for k, v in self.filters.items()},
        )

    def selection(self):
        return dict(segment=self.segment, slice=self.slice, include=self.include)

    def window(self, field, is_time=False):
        if is_time:
            return {
                field + "__gte": instant(self.previous),
                field + "__lt": instant(self.end + timedelta(days=1)),
            }
        return {field + "__range": (self.previous, self.end)}


def parse(report, params):
    today = timezone.localdate()
    field = serializers.DateField()
    start = field.run_validation(
        params.get("from_on", today if report.future else today - timedelta(days=29))
    )
    end = field.run_validation(
        params.get("through", today + timedelta(days=29) if report.future else today)
    )
    if end < start or (end - start).days > 365 or start.year <= 1 or end.year >= 9999:
        raise ValidationError("请选择连续 1 至 366 天的有效期间。")
    if report.snapshot and end > today:
        raise ValidationError("账龄截止日不能晚于今天。")
    if start.toordinal() <= (end - start).days + 2:
        raise ValidationError("前一期间超出范围。")
    choices = {m.key: m for m in report.measures}
    metric = label(params, "metric", choices, report.metric or report.measures[0].key)
    by = label(params, "by", report.dates, next(iter(report.dates)))
    group = label(params, "group", report.dimensions, report.group)
    grain = label(
        params,
        "grain",
        ("day", "week", "month"),
        "day" if (end - start).days <= 45 else "week" if (end - start).days <= 120 else "month",
    )
    order = label(params, "sort", ("high", "low", "count", "label"), "high")
    include = label(
        params, "include", ("all", "present", "absent", "positive", "negative", "zero"), "all"
    )
    key = bounded(params, "slice", 10)
    if key and key not in {str(left) for left, _ in spans(start, end, grain)}:
        raise ValidationError("请重新选择图表中的日期。")
    filters = {}
    for name in params.keys():
        if name in TRANSPORT_KEYS or name in Q_KEYS or (report.financial and name in MONEY_KEYS):
            continue
        if not name.startswith("f_") or name[2:] not in report.dimensions:
            raise ValidationError("报表不支持所选筛选条件。")
        val = bounded(params, name, 320)
        if val:
            filters[name[2:]] = val
    return Query(
        report=report,
        start=start,
        end=end,
        by=by,
        metric=choices[metric],
        group=group,
        grain=grain,
        sort=order,
        q=bounded(params, "q", 160).strip(),
        filters=filters,
        segment=bounded(params, "segment", 320),
        slice=key,
        include=include,
        today=today,
    )

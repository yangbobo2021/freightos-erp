# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Select one live, unpriced shipment issue per report fact before paging the review."""

from collections import Counter
from dataclasses import dataclass
from datetime import date
from math import ceil

from rest_framework.exceptions import ValidationError

from ...access import Conflict
from ...metrics.engine import evaluate
from ...metrics.query import TRANSPORT_KEYS
from ...metrics.views import validated

PAGE_SIZE = 12
SERVICE_FLAGS = ("missing_dep", "missing_arr", "awaiting", "pending_plan", "no_plan")
VOLUME_FLAGS = ("missing_kg", "missing_pieces", "missing_cbm")


@dataclass(frozen=True, slots=True)
class Candidate:
    shipment: int
    number: str
    flags: tuple[str, ...]
    reference: date | None
    report_day: date
    age: int | None

    def priority(self):
        # Departure precedes arrival. A late receipt is not proof of a late movement.
        return (self.age is None, -(self.age or 0), self.report_day, self.number, self.shipment)


def affected(fact, metric, flags, today):
    matching = tuple(key for key in flags if fact.values.get(key))
    if not matching or (metric in flags and metric not in matching):
        return None
    job, dates = fact.source
    anchor = None
    if dates:
        field = {"missing_dep": "etd", "missing_arr": "eta", "awaiting": "arrived"}.get(matching[0])
        anchor = dates.get(field)
    return Candidate(
        job.pk, job.number, matching, anchor, fact.day, (today - anchor).days if anchor else None
    )


def select(request, data):
    params = data["scope"]
    report_name = params.get("report")
    if report_name not in ("service", "volume") or set(params) & TRANSPORT_KEYS:
        raise ValidationError("请从准点与停留或货量报表重新选择明细。")
    query = validated(request, params)
    if params != {**query.scope(), **query.selection()}:
        raise ValidationError("请从准点与停留或货量报表重新选择明细。")
    candidates = []
    counts = Counter()
    flags = SERVICE_FLAGS if report_name == "service" else VOLUME_FLAGS
    focus = "awaiting" if query.metric.key == "open_dwell" else query.metric.key

    def include(fact):
        if found := affected(fact, focus, flags, query.today):
            candidates.append(found)
            counts.update(found.flags)

    report = evaluate(request.workspace, query, dict(limit=1), on_selected=include)
    if data["digest"] != report["digest"]:
        raise Conflict("数据或筛选条件已变化，请重新核对。")
    page = data["page"]
    pages = max(1, ceil(len(candidates) / PAGE_SIZE))
    if page > pages:
        raise ValidationError("跟进页码已超出当前范围，请重新核对。")
    candidates.sort(key=Candidate.priority)
    shown = candidates[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
    return dict(
        count=len(candidates),
        selected=report["selected"]["count"],
        page=page,
        pages=pages,
        page_size=PAGE_SIZE,
        flags=dict(counts),
        focus=focus if focus in flags else "",
        today=query.today,
        time_zone=request.workspace.time_zone,
        labels=dict(
            report=query.report.title,
            metric=query.metric.title,
            day=query.report.dates[query.by],
            group=query.report.metadata()["dimensions"][query.group],
        ),
        segment=report.get("selected_label") or "",
    ), shown

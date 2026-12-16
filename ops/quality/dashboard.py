# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Office observations. No relationship is inferred from coincident timestamps."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, Sum
from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.exceptions import ValidationError

from ..access import positive_id, require
from ..actions.definition import check_keys
from ..actions.models import ActionProposal
from ..dialogue.models import WorkTurn
from ..metrics import modeluse, recommendations
from ..metrics.query import instant
from .effort import MANAGERS, PROCESSES
from .models import JobEffort


@dataclass
class Period:
    start: date
    end: date
    by: str = "created"

    def window(self, field, clock=False):
        if clock:
            return {
                field + "__gte": instant(self.start),
                field + "__lt": instant(self.end + timedelta(days=1)),
            }
        return {field + "__range": (self.start, self.end)}


def ratio(part, total):
    return format(Decimal(part) * 100 / total, ".2f") if total else None


def rate(n, total):
    return dict(value=ratio(n, total), n=n, total=total)


def percentile(values, p):
    if values:
        return sorted(values)[(len(values) * p - 1) // 100]


def calls(workspace, q):
    records = defaultdict(list)
    for fact in modeluse.observations(workspace, q):
        row = fact.source
        info = row["result"]
        records[(row["model"], info.get("served_model"))].append(row)
    rows = []
    for (model, served), entries in records.items():
        status = Counter(row["status"] for row in entries)
        timings = []
        usage = []
        costs = defaultdict(Decimal)
        coverage = 0
        for row in entries:
            info = row["result"]
            if "elapsed_ms" in info:
                timings.append(info["elapsed_ms"])
            if tokens := info.get("usage"):
                usage.append(tokens)
            if price := info.get("estimate"):
                costs[price["currency"], price["edition"]] += Decimal(price["amount"])
                coverage += 1
        rows.append(
            dict(
                requested=model,
                served=served,
                status=dict(status),
                total=len(entries),
                latency=dict(
                    n=len(timings), p50_ms=percentile(timings, 50), p95_ms=percentile(timings, 95)
                ),
                tokens=dict(
                    n=len(usage),
                    input=sum(x["input"] for x in usage) if usage else None,
                    output=sum(x["output"] for x in usage) if usage else None,
                ),
                priced=coverage,
                uncosted=len(entries) - coverage,
                estimates=[
                    dict(currency=k, edition=e, amount=format(v, "f"))
                    for (k, e), v in sorted(costs.items())
                ],
            )
        )
    # The call log is newest first. Summary order must not depend on which
    # model happened to respond last, or whether the latest request failed.
    return sorted(rows, key=lambda x: (x["requested"], not x["served"], x["served"] or ""))


def outcomes(ws, q):
    keys = ("adoption", "conversion", "on_time", "settled", "completion", "met")
    totals = Counter()
    hits = Counter()
    count = 0
    for fact in recommendations.observations(ws, q):
        count += 1
        for key in keys:
            x = fact.values.get(key)
            if x is not None:
                totals[key] += 1
                hits[key] += int(bool(x))
    return dict(proposed=count, **{k: rate(hits[k], totals[k]) for k in keys})


def effort(ws, q, page):
    rows = JobEffort.objects.filter(workspace=ws, shipment__workspace=ws, **q.window("worked_on"))
    jobs = {}
    steps = defaultdict(Counter)
    total = Counter()
    active = (
        rows.filter(void_reason="")
        .values("shipment_id", "shipment__number", "process", "assisted")
        .annotate(n=Count("pk"), minutes=Sum("minutes"))
        .order_by("-shipment_id", "process")
    )
    for item in active.iterator():
        job = item["shipment_id"]
        data = jobs.setdefault(
            job,
            dict(
                id=job, number=item["shipment__number"], minutes=0, assisted=0, manual=0, entries=0
            ),
        )
        mode = "assisted" if item["assisted"] else "manual"
        for part in (data, total, steps[item["process"]]):
            part["minutes"] += item["minutes"]
            part[mode] += item["minutes"]
            part["entries"] += item["n"]
    return dict(
        count=len(jobs),
        voided=rows.exclude(void_reason="").count(),
        minutes=total["minutes"] or None,
        assisted=total["assisted"] if jobs else None,
        manual=total["manual"] if jobs else None,
        mean_minutes=format(Decimal(total["minutes"]) / len(jobs), ".2f") if jobs else None,
        entries=total["entries"],
        steps=[
            dict(
                title=PROCESSES[k].split("|"),
                manual=c["manual"],
                assisted=c["assisted"],
                minutes=c["minutes"],
            )
            for k, c in sorted(steps.items())
        ],
        rows=list(jobs.values())[(page - 1) * 25 : page * 25],
        page=page,
    )


def report(req):
    require(req, MANAGERS)
    p = req.query_params
    check_keys(p, ("start", "end", "page"))
    today = timezone.localdate()
    start = s.DateField().run_validation(p.get("start", today - timedelta(days=29)))
    end = s.DateField().run_validation(p.get("end", today))
    if not date(2, 1, 1) <= start <= end <= today or (end - start).days > 365:
        raise ValidationError("请核对统计起止日，最多一年且不得晚于今天。")
    ws = req.workspace
    q = Period(start, end)
    actions = ActionProposal.objects.filter(workspace=ws, **q.window("created_at", True))
    channels = defaultdict(Counter)
    for row in actions.values("channel", "status").annotate(n=Count("pk")):
        channels[row["channel"]][row["status"]] += row["n"]
    now = timezone.now()
    expired = actions.filter(status="proposed", expires_at__lte=now).count()
    activity = WorkTurn.objects.filter(workspace=ws, kind="answer", **q.window("created_at", True))
    return dict(
        start=start,
        end=end,
        zone=ws.time_zone,
        as_of=now,
        training=ws.training,
        usage=calls(ws, q),
        outcomes=outcomes(ws, q),
        effort=effort(ws, q, positive_id(p.get("page", 1))),
        actions=[
            dict(
                channel=k,
                total=sum(c.values()),
                executed=c["executed"],
                cancelled=c["cancelled"],
                proposed=c["proposed"],
            )
            for k, c in sorted(channels.items())
        ],
        expired=expired,
        turns=activity.count(),
        degraded=activity.filter(reply__degraded=True).count(),
    )

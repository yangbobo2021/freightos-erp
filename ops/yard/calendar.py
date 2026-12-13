# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Intersect booking calendars in arrival time, without rounding to a local wall-clock grid."""

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, timedelta

from django.db.models import Q
from django.utils import timezone

from ..boards.freight import canonical_digest, ensure
from ..road import places
from . import demand as a
from .models import YardSpan, YardUse

MINUTE = a.MINUTE
MAX_POINTS = 500
MAX_ADVANCES = 12000
MAX_SPANS = 30000


@dataclass
class Plan:
    steps: list
    estimate: int | None
    samples: int
    duration: int
    key: str
    score: int


class Busy:
    def __init__(self, blocks):
        merged = []
        for lo, hi in sorted(blocks):
            if lo >= hi:
                continue
            if merged and merged[-1][1] >= lo:
                merged[-1] = (merged[-1][0], max(hi, merged[-1][1]))
            else:
                merged.append((lo, hi))
        self.items = merged
        self.until = [x[1] for x in merged]

    def next(self, start, span):
        i = bisect_right(self.until, start)
        while i < len(self.items) and start + span > self.items[i][0]:
            start = self.items[i][1]
            i += 1
        return start


def fields(r, data):
    d = {k: data[k].astimezone(UTC) for k in ("earliest", "latest")}
    d["policy"] = data["policy"]
    if not r.pk:
        for key in a.DETAILS:
            v = getattr(r, key)
            d[key] = (
                v.pk if hasattr(v, "pk") else str(v) if key in ("height", "gross", "cargo") else v
            )
    return d


def roster(r, lo, hi):
    rivals = a.rivals(r).filter(
        Q(state__in=a.CURRENT, start__lt=hi, end__gt=lo)
        | Q(arrived__lt=hi, departed__gt=lo)
        | Q(arrived__lt=hi, departed=None, state__in=a.INSIDE)
    )
    out = []
    now = timezone.now()
    for x in rivals.only("state", "start", "end", "arrived", "departed"):
        if x.state in a.CURRENT:
            out.append((x.start, x.end))
        if x.arrived:
            out.append((x.arrived, x.departed or now))
    return Busy(out)


def slots(r, phases, lo, hi):
    kinds = {"gate", "scale", *a.BAYS[r.service]}
    eligible = list(
        r.yard.points.filter(kind__in=kinds, state="active")
        .prefetch_related("blocks")
        .order_by("priority", "code")[: MAX_POINTS + 1]
    )
    ensure(len(eligible) <= MAX_POINTS, "本次候选位置超过上限，请按独立作业场区安排。")
    ranges = defaultdict(list)
    booked = defaultdict(int)
    held = (
        YardSpan.objects.filter(point__in=eligible, held=True, start__lt=hi, end__gt=lo)
        .exclude(plan__visit_id=r.pk)
        .only("point_id", "start", "end")[: MAX_SPANS + 1]
    )
    ensure(len(held) <= MAX_SPANS, "本次跨度内预约过多，请缩短查找时段。")
    for x in held:
        ranges[x.point_id].append((x.start, x.end))
        booked[x.point_id] += int((min(x.end, hi) - max(x.start, lo)) // MINUTE)
    actual = (
        YardUse.objects.filter(point__in=eligible, began__lt=hi)
        .filter(Q(completed=None) | Q(completed__gt=lo))
        .exclude(visit_id=r.pk)
        .select_related("span")[: MAX_SPANS - len(held) + 1]
    )
    ensure(len(actual) + len(held) <= MAX_SPANS, "本次跨度内实占过多，请缩短查找时段。")
    now = timezone.now()
    for x in actual:
        expected = x.began + (x.span.end - x.span.start if x.span_id else MINUTE)
        ranges[x.point_id].append((x.began, x.completed or max(now, expected)))
    calendars = {}
    for p in eligible:
        ranges[p.pk].extend(
            (b.start, b.end)
            for b in p.blocks.all()
            if not b.revoked and b.start < hi and b.end > lo
        )
        calendars[p.pk] = Busy(ranges[p.pk])
    choices = []
    for key, offset, length in phases:
        units = [(p, calendars[p.pk], booked[p.pk]) for p in eligible if a.compatible(r, p, key)]
        if not units:
            return [], key
        choices.append((key, offset, length, units))
    return choices, ""


def solve(board, r, d):
    stop = a.validate(r)
    lo = d["earliest"].astimezone(UTC)
    hi = d["latest"].astimezone(UTC)
    ensure(lo < hi and hi - lo <= timedelta(days=31), "请核实到离场时间，单次比较不超过 31 天。")
    policy = d["policy"]
    n, estimate = a.frequency(r, lo)
    minutes = max(r.duration, estimate or 0) if policy == "steady" else r.duration
    if r.service == "weigh":
        minutes = max(minutes, r.yard.scale)
    phases = list(a.phases(r, minutes))
    duration = sum(phases[-1][1:], timedelta(0))
    windows = places.ranges(r.yard.site, lo, hi, duration // MINUTE)
    if not windows:
        return [], "未找到足够长的连续营业时段。|No contiguous business hours long enough."
    left, right = lo, hi - duration
    if stop:
        _, offset, span = next(x for x in phases if x[0] == "service")
        low, high = a.bounds(stop, offset, span)
        left, right = max(left, low), min(right, high)
        if left > right:
            return (
                [],
                "请核实预约是否能覆盖已派车作业时段及客户窗口。|Cannot cover the dispatched service within customer hours.",
            )
    busy = roster(r, lo, hi)
    resources, missing = slots(r, phases, lo, hi)
    if missing:
        zh, en = a.PHASES[missing].split("|")
        return [], f"缺少符合车型、重量、方向及货类的{zh}位置。|No compatible position for {en}."
    seed = canonical_digest(
        board.ws.pk,
        board.req.member.pk,
        r.pk,
        r.version,
        fields(r, d),
        r.yard.site.version,
        r.yard.version,
        r.customer.version,
        r.carrier.version if r.carrier_id else None,
        r.shipment.version if r.shipment_id else None,
        [r.order.version, stop.version, stop.run.version, stop.run.shift.version] if stop else [],
        n,
        estimate,
        minutes,
    )
    options = []
    tries = 0
    stride = max(5, min(30, minutes)) * MINUTE
    for start, finish in windows:
        t = max(start, left)
        last = min(finish - duration, right)
        while t <= last and len(options) < 12:
            tries += 1
            if tries > MAX_ADVANCES:
                return options[
                    :5
                ], "命中搜索上限，请缩短比较窗口。|Search limited. Narrow the time window."
            # For any blocked phase, earlier arrivals are impossible until at least
            # one of its compatible positions can accommodate that phase in full.
            jump = busy.next(t, duration)
            if jump > t:
                t = jump
                continue
            schedule = []
            use = 0
            for key, offset, length, units in resources:

                def score(row, when=t + offset, length=length):
                    p, calendar, booked = row
                    return (
                        calendar.next(when, length),
                        booked if policy == "spread" else 0,
                        p.priority,
                        p.code,
                    )

                chosen = min(units, key=score)
                p, calendar, booked = chosen
                actual = calendar.next(t + offset, length)
                jump = max(jump, actual - offset)
                use += booked
                schedule.append((key, p, actual, actual + length))
            if jump > t:
                t = jump
                continue
            tag = canonical_digest(
                seed,
                [(k, p.pk, p.version, st, en) for k, p, st, en in schedule],
                use if policy == "spread" else None,
            )
            options.append(Plan(schedule, estimate, n, minutes, tag, use))
            t += stride
        if len(options) >= 12:
            break
    if policy == "spread":
        options.sort(key=lambda x: (x.score, x.steps[0][2]))
    return (
        options[:5],
        ""
        if options
        else "车辆、司机、设备或设施的可用时段不能衔接。|Vehicle, driver, equipment or facility times conflict.",
    )

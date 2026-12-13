# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Bounded search of commercial services, with historical connection margins."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from heapq import heappop, heappush
from itertools import count
from math import ceil

from django.db.models import Prefetch
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..boards.freight import ensure
from . import orders as o
from . import timetable as t
from .models import RailCall, RailTrain

POLICIES = {
    "early": "优先到达|Earliest arrival",
    "robust": "保留晚点余量|Protect connections",
    "direct": "减少换车|Fewer connections",
    "short": "减少里程|Shorter route",
}
LIMIT = 12000
COMPLETE = 160


@dataclass(frozen=True)
class Ride:
    train: RailTrain
    first: RailCall
    last: RailCall

    @property
    def sectors(self):
        return range(self.first.seq, self.last.seq)

    @property
    def km(self):
        return sum(self.train.stops[i - 1].km for i in self.sectors)

    @property
    def key(self):
        return (self.train.pk, self.first.seq, self.last.seq)

    @property
    def via(self):
        return [self.train.stops[i].station_id for i in self.sectors]


def trains(r, include=None):
    q = RailTrain.objects.filter(
        workspace=r.workspace,
        state="open",
        carrier__active=True,
        departs__lt=r.deadline,
        arrives__gt=r.ready,
    ).exclude(carrier_id__in=r.excluded)
    if r.restricted:
        q = q.filter(carrier_id=r.operator_id)
    if include:
        q = q.filter(pk__in=include)
    stop_rows = RailCall.objects.select_related("station__operator").order_by("seq")
    rows = list(
        q.select_related("carrier")
        .prefetch_related(Prefetch("calls", queryset=stop_rows, to_attr="stops"))
        .order_by("departs", "pk")[:801]
    )
    ensure(len(rows) <= 800, "时间窗内班列超过 800 趟，请限定班次。")
    categories = o.scope(r)
    for train in rows:
        if categories.issubset(train.categories):
            try:
                t.path_ready(train, train.stops)
            except ValidationError:
                continue
            yield train


def interchange(prev, train, first, slack):
    if prev.last.station_id != first.station_id:
        return False
    if prev.train.carrier_id != train.carrier_id and "interchange" not in first.station.services:
        return False
    return prev.last.start + timedelta(minutes=first.station.transfer + slack) <= first.end


def follows(r, route, train, first, slack):
    if not first.cutoff or first.cutoff < r.confirmed_at or r.ready > first.end:
        return False
    if not route:
        return first.station_id == r.origin_id
    return (
        len(route) <= r.transfers
        and all(x.train != train for x in route)
        and (route[-1].train.gauge == train.gauge or r.reload)
        and interchange(route[-1], train, first, slack)
    )


def corridor(r, route):
    ids = iter(k for leg in route for k in leg.via)
    return all(need in ids for need in r.corridor)


def enumerate_paths(r, available, params):
    by_station = defaultdict(list)
    for train in available:
        for stop in train.stops[:-1]:
            if stop.cutoff:
                by_station[stop.station_id].append((train, stop))
    required = params["trains"]
    queue = []
    tie = count()
    heappush(queue, (r.ready, next(tie), r.origin_id, ()))
    expansions = 0
    found = []
    while queue:
        when, _, at, route = heappop(queue)
        for train, first in by_station[at]:
            expansions += 1
            if expansions > LIMIT:
                return found, True
            if required and (len(required) <= len(route) or train.pk != required[len(route)]):
                continue
            if not follows(r, route, train, first, params["slack"]):
                continue
            for last in train.stops[first.seq :]:
                if last.start > r.deadline:
                    break
                if not last.drop:
                    continue
                expansions += 1
                if expansions > LIMIT:
                    return found, True
                extended = (*route, Ride(train, first, last))
                if last.station_id == r.destination_id:
                    if (not required or len(required) == len(extended)) and corridor(r, extended):
                        found.append(extended)
                        if len(found) >= COMPLETE:
                            return found, True
                elif len(extended) <= r.transfers and all(
                    leg.first.station_id != last.station_id for leg in extended
                ):
                    heappush(queue, (last.start, next(tie), last.station_id, extended))
    return found, False


def rebuild(r, data, slack):
    available = {x.pk: x for x in trains(r, [x[0] for x in data])}
    route = []
    for pk, first, last in data:
        train = available.get(pk)
        ensure(train and 1 <= first < last <= len(train.stops), "原班列已不可用。")
        start, end = train.stops[first - 1], train.stops[last - 1]
        ensure(
            follows(r, route, train, start, slack) and end.drop and end.start <= r.deadline,
            "时刻或站点已变，请重新配载。",
        )
        route.append(Ride(train, start, end))
    ensure(
        route[-1].last.station_id == r.destination_id and corridor(r, route), "路径与委托不再匹配。"
    )
    return route


def history(r, options):
    latest = min(timezone.now(), max(leg.first.end for path in options for leg in path))
    earliest = min(
        timezone.now(), min(leg.first.end for path in options for leg in path)
    ) - timedelta(days=365)
    stops = {leg.last.station_id for path in options for leg in path}
    carriers = {leg.train.carrier_id for path in options for leg in path}
    rows = RailCall.objects.filter(
        workspace=r.workspace,
        station_id__in=stops,
        train__carrier_id__in=carriers,
        inbound__isnull=False,
        inbound__lt=latest,
        inbound__gte=earliest,
    ).order_by("-inbound", "-pk")
    by = defaultdict(list)
    for carrier, service, station, gauge, start, actual in rows.values_list(
        "train__carrier_id", "train__service", "station_id", "train__gauge", "start", "inbound"
    ).iterator():
        by[(carrier, service, station, gauge)].append(
            (actual, max(0, ceil((actual - start).total_seconds() / 60)))
        )
    return by


def analysis(route, samples):
    rows = []
    for i, ride in enumerate(route):
        cutoff = min(timezone.now(), ride.first.end)
        key = (ride.train.carrier_id, ride.train.service, ride.last.station_id, ride.train.gauge)
        observed = []
        for actual, late in samples.get(key, []):
            if actual < cutoff - timedelta(days=365):
                break
            if actual < cutoff:
                observed.append(late)
                if len(observed) >= 90:
                    break
        n = len(observed)
        p80 = sorted(observed)[(n * 4 + 4) // 5 - 1] if n >= 5 else None
        rows.append(dict(n=n, p80=p80))
    return rows


def score(r, route, samples, policy):
    history = analysis(route, samples)
    for i, (hop, data) in enumerate(zip(route, history, strict=True)):
        if i + 1 < len(route):
            target = route[i + 1].first.end - timedelta(minutes=hop.last.station.transfer)
        else:
            target = r.deadline
        data["buffer"] = int((target - hop.last.start).total_seconds() // 60)
        data["margin"] = data["buffer"] - data["p80"] if data["p80"] is not None else None
    shortfall = sum(max(0, -v["margin"]) for v in history if v["margin"] is not None)
    unknown = sum(v["margin"] is None for v in history)
    worst = min((v["margin"] for v in history if v["margin"] is not None), default=0)
    end = route[-1].last.start
    km = sum(leg.km for leg in route)
    ties = tuple(x.key for x in route)
    rank = {
        "early": (end, len(route), km),
        "direct": (len(route), end, km),
        "robust": (bool(shortfall), shortfall, unknown, -worst, end, len(route), km),
        "short": (km, len(route), end),
    }[policy]
    return (*rank, ties), dict(history=history, shortfall=shortfall, unknown=unknown, km=str(km))

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Build one coordinated plan, or verify the same choices against a fresh manifest."""

import json
from datetime import timedelta

from django.core.serializers.json import DjangoJSONEncoder
from django.utils import timezone
from rest_framework import serializers

from ..access import Conflict
from ..boards.freight import canonical_digest
from ..notices.timing import airport_zone
from . import allocation, disruption, planner
from .allocation import MAX_BOOKINGS, MAX_ROUTES, Route
from .common import Amount, demand

ALGORITHM = "air-recovery-1"
MAX_POOL = 4000


class Search(serializers.Serializer):
    ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1, max_value=2**63 - 1),
        min_length=1,
        max_length=MAX_BOOKINGS,
    )
    priority = serializers.ChoiceField(
        choices=("deadline", "arrival", "continuity"), default="deadline"
    )
    days = serializers.IntegerField(min_value=1, max_value=14, default=7)
    via = serializers.IntegerField(min_value=0, max_value=3, default=2)
    same_carrier = serializers.BooleanField(default=True)

    def validate_ids(self, ids):
        demand(len(set(ids)) == len(ids), "请勿重复选择同一笔订舱。")
        return sorted(ids)


def freeze(data):
    return json.loads(json.dumps(data, cls=DjangoJSONEncoder))


def airports_day(value, place):
    return value.astimezone(airport_zone(place)).date()


def paths(order, info, window, pool, now):
    if info["blocked"]:
        return [], []
    origin, after, flown = planner.start_of(order)
    remaining = [h.flight for h in planner.active_hops(order) if not h.depart]
    booked = tuple(f.pk for f in remaining)
    held = set(booked)
    airlines = {f.carrier.casefold().strip() for f in remaining}
    service_pool = pool
    if window["same_carrier"]:
        service_pool = [f for f in pool if f.carrier.casefold().strip() in airlines]
    d = dict(window, priority="arrival", min_transfer=order.min_transfer, recorded=False)
    amount = Amount.of(order)
    options, buffer, excluded = planner.choices_for(
        order.workspace_id,
        origin,
        info["destination"],
        amount,
        d,
        after=after,
        flown=flown,
        skip=order.pk,
        pool=service_pool,
        now=now,
    )
    excluded["carrier"] = len(pool) - len(service_pool)
    pairs = []
    for chain in options:
        if info["ready"] and airports_day(chain[0].cutoff, origin) < info["ready"]:
            excluded["ready"] += 1
            continue
        ids = tuple(f.pk for f in chain)
        final = chain[-1].arrive
        end = airports_day(final, info["destination"])
        count = max(len(ids), len(booked)) - len(held.intersection(ids))
        limit = info["deadline"]
        minutes = (final - window["earliest"]) // timedelta(minutes=1)
        route = Route(
            ids,
            tuple(f for f in ids if f not in held),
            amount,
            bool(limit and end <= limit),
            minutes,
            count,
        )
        metadata = dict(
            operation="check" if ids == booked else "replace",
            arrival=end,
            late_days=max(0, (end - limit).days) if limit else 0,
            spare=buffer(chain),
            new_carrier=any(f.carrier.casefold().strip() not in airlines for f in chain),
        )
        pairs.append((route, metadata))

    # Do not release a working plan just because another option is faster.
    # For a late but valid route, consider only options that save arrival time.
    keep = next((p for p in pairs if p[1]["operation"] == "check"), None)
    if keep:
        pairs = [p for p in pairs if p[0].end < keep[0].end and keep[1]["late_days"]] + [keep]
    if window["priority"] == "continuity":
        pairs.sort(key=lambda p: (p[0].changes, p[0].end, p[0].flights))
    info["eligible"] = len(pairs)
    info["limited"] = len(pairs) > MAX_ROUTES
    info["excluded"] = excluded
    subset = pairs[:MAX_ROUTES]
    if keep and keep not in subset:
        subset[-1] = keep
    info["tested"] = len(subset)
    return [p[0] for p in subset], [p[1] for p in subset]


def matrix(flight, selection, anchor, now):
    until = anchor + timedelta(days=selection["days"])
    window = dict(selection, earliest=anchor, latest=until)
    waiting = disruption.waiting(flight, selection["ids"])
    if sorted(waiting) != selection["ids"]:
        raise Conflict("所选的待复核订舱已变化，请刷新后重新选择。")
    pool = list(planner.flight_pool(flight.workspace_id, anchor, until)[: MAX_POOL + 1])
    demand(len(pool) <= MAX_POOL, "窗口内航班超过 4000，请缩短查询时段。")
    details = {}
    choices = {}
    summaries = {}
    for pk, (order, tasks) in waiting.items():
        details[pk] = disruption.detail(order, tasks)
        choices[pk], summaries[pk] = paths(order, details[pk], window, pool, now)
    needed = {i for options in choices.values() for r in options for i in r.flights}
    flights = {f.pk: f for f in pool if f.pk in needed}
    free = {i: planner.capacity(f) for i, f in flights.items()}
    # Bind the search space too. A version or available load change to a
    # considered alternative invalidates the review, even when not selected.
    basis = canonical_digest(
        [(b, [(r.flights, r.additional) for r in routes]) for b, routes in choices.items()],
        [(i, f.version, free[i].payload()) for i, f in flights.items()],
    )
    return dict(
        window=window,
        details=details,
        routes=choices,
        metadata=summaries,
        flights=flights,
        free=free,
        basis=basis,
        pool_size=len(pool),
    )


def conflict_rows(routes, used, free):
    return sorted(
        {
            i
            for r in routes
            for i in r.additional
            if not (used.get(i, Amount()) + r.load).fits(free[i])
        }
    )


def build(flight, filters, anchor, *, verify=None):
    now = timezone.now()
    data = matrix(flight, filters, anchor, now)
    routes = data["routes"]
    flights, free = data["flights"], data["free"]
    if verify is not None:
        selected, status = verify
        if any(i not in routes or not 0 <= idx < len(routes[i]) for i, idx in selected.items()):
            raise Conflict()
    else:
        selected, status = allocation.allocate(routes, free, filters["priority"])
    used = allocation.capacity_for(routes, selected)
    if not all(q.fits(free[f]) for f, q in used.items()):
        raise Conflict("航段余舱发生变化，请重算联合改配。")
    details = data["details"]
    visible = set()
    for pk, row in details.items():
        if pk not in selected:
            if not row["blocked"]:
                row["blocked"] = (
                    "routes"
                    if not routes[pk]
                    else "timeout"
                    if status == "timeout"
                    else "capacity"
                    if status == "optimal"
                    else "unassigned"
                )
                row["shared"] = conflict_rows(routes[pk], used, free)
                visible.update(row["shared"])
            continue
        idx = selected[pk]
        option = routes[pk][idx]
        chosen = data["metadata"][pk][idx]
        row["choice"] = dict(
            chosen,
            flights=option.flights,
            added=option.additional,
            changes=option.changes,
            additional=option.load.payload(),
        )
        visible.update(option.flights)
    manifest = []
    for i in sorted(visible):
        q = used.get(i, Amount())
        manifest.append(
            dict(
                disruption.service(flights[i]),
                available=free[i].payload(),
                additional=q.payload(),
                after=(free[i] - q).payload(),
            )
        )
    response = freeze(
        dict(
            algorithm=ALGORITHM,
            flight=disruption.service(flight),
            window=data["window"],
            basis=data["basis"],
            status=status,
            scanned=data["pool_size"],
            rows=list(details.values()),
            manifest=manifest,
            proposed=len(selected),
        )
    )
    return response, selected

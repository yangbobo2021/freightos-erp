# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Build feasible tours, then assign disjoint order sets across the available fleet."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, timedelta

from django.db.models import prefetch_related_objects
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..boards.freight import canonical_digest, ensure
from ..boards.sheets import message
from . import routing as route
from .routing import ZERO, History, NotFeasible, Vehicle

FOCI = {"cost": "运次成本|Trip cost", "empty": "减少空驶|Deadhead", "slack": "时间余量|Time buffer"}
OBJECTIVES = list(FOCI)
WIDTH = 60
POOL = 100
SETS = 180


def view(cost, empty, slack, km, end, focus):
    if focus == "cost":
        return cost, empty, km, -slack, end
    if focus == "empty":
        return empty, km, cost, -slack, end
    return -slack, end, cost, empty, km


def grade(t, focus):
    return view(t.cost, t.empty, t.slack, t.km, t.at, focus)


def next_time(when):
    when = when.astimezone(UTC)
    return when.replace(second=0, microsecond=0) + timedelta(minutes=5 - when.minute % 5)


def fill_departures(rows, now):
    for row in rows:
        if not row["depart"]:
            row["depart"] = max(next_time(now), row["shift"].start)


def distinct(items, key):
    returned = set()
    for item in items:
        k = key(item)
        if k not in returned:
            yield item
            returned.add(k)


@dataclass(slots=True)
class Solution:
    trips: tuple = ()
    delivered: frozenset = frozenset()
    cost: object = ZERO
    empty: object = ZERO
    km: object = ZERO
    slack: int = 100000
    minutes: int = 0
    score: tuple = (0,) * 9

    def rank(self, focus):
        return (
            self.score,
            view(self.cost, self.empty, self.slack, self.km, self.minutes, focus),
            len(self.trips),
        )

    def add(self, truck, tour, weight):
        return Solution(
            self.trips + ((truck, tour),),
            self.delivered | tour.covered,
            self.cost + tour.cost,
            self.empty + tour.empty,
            self.km + tour.km,
            min(self.slack, tour.slack),
            self.minutes + route.roster.minutes(tour.at - truck.start),
            tuple(a + b for a, b in zip(self.score, weight, strict=True)),
        )

    def signature(self):
        return tuple((vehicle.s.pk, tour.sequence) for vehicle, tour in self.trips)


class Work:
    def __init__(self, board, d, *, replay=False, replacing=False):
        self.matrix = m = d["matrix"]
        self.why = defaultdict(dict)
        self.jobs = {}
        self.all = {}
        self.pinned = {}
        self.windows = {}
        self.durations = {}
        self.vehicles = []
        self.reasons = {}
        self.require = {}
        self.current = timezone.now()
        self.clip = False
        self.coverage = {}
        self.visited = 0
        self.complete = 0
        shift_ids = [row["shift"].pk for row in d["teams"]]
        ensure(len(set(shift_ids)) == len(shift_ids), "同一个班次只能提供一次。")
        fill_departures(d["teams"], self.current)
        points = {}
        orders = [x["order"] for x in d["orders"]]
        ensure(len({o.pk for o in orders}) == len(orders), "同一委托不可重复安排。")
        for row in d["orders"]:
            if pin := row.get("pinned"):
                ensure(pin.pk in shift_ids, "指定班次不在候选车组内。")
                self.pinned[row["order"].pk] = pin.pk
        ensure(m.state == "active", "请选用已核准的路段版本。")
        for r in orders:
            points.update({r.loading_id: r.loading, r.unloading_id: r.unloading})
            self.all[r.pk] = r
        for row in d["teams"]:
            points.update({row[k].pk: row[k] for k in ("origin", "destination")})
        prefetch_related_objects(list(points.values()), "closures", "warehouse")
        self.history = History(board.ws, set(points), d["history"])
        for r in orders:
            r.loading = points[r.loading_id]
            r.unloading = points[r.unloading_id]
            try:
                ensure(
                    r.state == "open"
                    or replay
                    or (replacing and r.state in ("planned", "released")),
                    "委托已被占用。",
                )
                if r.previous_id and r.previous.state == "open":
                    ensure(r.previous_id in self.all, "需同时计划未分配的上段委托。")
                    self.require[r.pk] = r.previous_id
                self.windows[r.pk], self.windows[-r.pk] = route.validated(r)
                self.durations[r.pk] = self.history.stop(r, True)
                self.durations[-r.pk] = self.history.stop(r, False)
                self.jobs[r.pk] = r
            except ValidationError as ex:
                self.why[r.pk][0] = message(ex.detail)
        self.arcs = {
            (e.origin_id, e.destination_id): e
            for e in m.arcs.filter(origin_id__in=points, destination_id__in=points)
        }
        self.points = points
        self.inputs = dict(
            matrix=(m.pk, m.version, m.digest),
            sites=sorted((p.pk, p.version) for p in points.values()),
            history=canonical_digest(self.history.proof),
            orders=[
                (
                    r.pk,
                    r.version,
                    r.previous.version if r.previous else 0,
                    r.outbound.version if r.outbound else 0,
                    r.shipment.version if r.shipment else 0,
                    r.container.version if r.container else 0,
                )
                for r in orders
            ],
            teams=[],
        )
        for row in d["teams"]:
            s = row["shift"]
            row["origin"] = points[row["origin"].pk]
            row["destination"] = points[row["destination"].pk]
            record = dict(
                pk=s.pk,
                version=s.version,
                resources=[(x.number, x.version) for x in [s.fleet, s.rule, *s.units, *s.crew]],
            )
            self.inputs["teams"].append(record)
            if replay:
                continue
            try:
                candidate = Vehicle(self, row, self.current)
            except (NotFeasible, ValidationError) as ex:
                self.reasons[s.number] = (
                    message(ex.detail) if isinstance(ex, ValidationError) else str(ex)
                )
            else:
                record["evidence"] = candidate.evidence
                self.vehicles.append(candidate)

    def reason(self, k, s, why):
        self.why[k].setdefault(s.number, why)

    def score(self, ids):
        if ids not in self.coverage:
            tally = [0] * 9
            for k in ids:
                tally[self.all[k].priority - 1] -= 1
            self.coverage[ids] = tuple(tally)
        return self.coverage[ids]

    def trim(self, states):
        if len(states) <= WIDTH:
            return states
        self.clip = True

        # Retain cheap, urgent and sparse-network alternatives, including in-progress loads.
        def key(t):
            return t.covered, t.load, t.place.pk

        ordered = sorted(states, key=lambda t: (self.score(t.covered | t.load), t.at, t.km, t.cost))
        by_load = sorted(states, key=lambda t: (self.score(t.covered), t.empty, t.km, t.at))
        by_deadline = sorted(states, key=lambda t: (t.at, t.cost, t.empty))
        mixed = []
        for a, b, c in zip(ordered, by_load, by_deadline, strict=True):
            mixed.extend((a, b, c))
        return list(distinct(mixed, key))[:WIDTH]

    def enumerate(self, v):
        completed = defaultdict(dict)
        options = sorted(
            v.allowed, key=lambda k: (v.allowed[k].priority, v.allowed[k].collect_by, k)
        )
        states = [v.initial]
        # A partial schedule need not have a usable path back to base yet.
        for _ in range(len(options) * 2):
            children = []
            for t in states:
                codes = [-k for k in sorted(t.load)] + [
                    k for k in options if k not in t.covered and k not in t.load
                ]
                for code in codes:
                    self.visited += 1
                    try:
                        nxt = v.extend(t, code)
                    except NotFeasible as ex:
                        if len(t.sequence) <= 1 and (not t.load or code < 0):
                            self.reason(abs(code), v.s, str(ex))
                        continue
                    if len(nxt.covered) < len(options):
                        children.append(nxt)
                    if nxt.load:
                        continue
                    try:
                        trip = v.extend(nxt, 0)
                    except NotFeasible as ex:
                        if len(nxt.covered) == 1:
                            self.reason(abs(code), v.s, str(ex))
                        continue
                    self.complete += 1
                    best = completed[trip.covered]
                    for focus in OBJECTIVES:
                        if focus not in best or grade(trip, focus) < grade(best[focus], focus):
                            best[focus] = trip
            if not children:
                break
            states = self.trim(children)
        return completed

    def solve(self, focus, collection):
        frontier = [Solution()]
        for truck, by_set in collection:
            choices = [(b[focus], self.score(k)) for k, b in by_set.items()]
            choices.sort(key=lambda x: (x[1], grade(x[0], focus)))
            if len(choices) > POOL:
                self.clip = True
                singles = [x for x in choices if len(x[0].covered) == 1]
                choices = list(distinct(choices[:POOL] + singles, key=lambda x: x[0].covered))
            best = {k.delivered: k for k in frontier}
            for plan in frontier:
                for tour, score in choices:
                    if plan.delivered.isdisjoint(tour.covered):
                        trial = plan.add(truck, tour, score)
                        current = best.get(trial.delivered)
                        if current is None or trial.rank(focus) < current.rank(focus):
                            best[trial.delivered] = trial
            queue = sorted(best.values(), key=lambda k: k.rank(focus))
            if len(queue) > SETS:
                self.clip = True
                # Do not force use of a vehicle merely because it is considered early.
                queue = queue[: SETS - 1] + [best[frozenset()]]
            frontier = queue
        return next(
            x
            for x in frontier
            if all(
                k not in x.delivered or parent in x.delivered for k, parent in self.require.items()
            )
        )

    def candidates(self, focus):
        pool = []
        for v in self.vehicles:
            options = self.enumerate(v)
            possible = set().union(*options)
            for k in possible:
                self.why[k][v.s.number] = "有可行安排，按覆盖和目标取舍"
            if options:
                pool.append((v, options))
        choices = []
        seen = set()
        for priority in dict.fromkeys([focus, *FOCI]):
            plan = self.solve(priority, pool)
            if plan.delivered and plan.signature() not in seen:
                choices.append((priority, plan))
                seen.add(plan.signature())
        return choices

    def problems(self, solution):
        gaps = []
        for k, r in self.all.items():
            if k in solution.delivered:
                continue
            reasons = self.why[k]
            reason = " · ".join(
                (str(code) + " " if code else "") + why for code, why in reasons.items()
            )
            if k in self.require and self.require[k] not in solution.delivered:
                reason = "上段未分配 · " + reason
            gaps.append(
                dict(
                    order=k,
                    number=r.number,
                    reference=r.reference,
                    reason=reason or "没有可用班次或未在搜索范围内找到可行路线",
                )
            )
        return gaps

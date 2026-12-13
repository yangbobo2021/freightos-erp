# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Constraint checks and a replayable schedule for one pickup-and-delivery tour."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, timedelta
from decimal import Decimal
from math import ceil

from django.db.models import Q

from ..boards.freight import amount_text as num
from ..boards.freight import ensure
from ..money import cash
from ..movement import REVIEWED
from . import cartage as op
from . import places, roster
from .models import RoadRun, RoadStop

ZERO = Decimal(0)
END_STATES = ("void", "declined", "complete", "closed")
RUN_STATES = {
    "planned": "待派发|Planned",
    "offered": "待司机接单|Offered",
    "accepted": "已接单|Accepted",
    "active": "运输中|En route",
    "hold": "需处理|Issue",
    "complete": "已完成|Complete",
    "closed": "已结清|Settled",
    "void": "已撤回|Withdrawn",
    "declined": "已退回|Declined",
}
STOPS = {
    "pickup": "提货|Pick up",
    "drop": "交付|Deliver",
    "base": "收车点|End point",
    "return": "退回交接|Return",
    "stage": "经停|Staging",
}
ACTIVE = "active"
MINUTES = timedelta(minutes=1)
MIN_SAMPLE = 5
STANDARD_POOL = {"general", "electronics", "apparel", "fragile", "mail"}


class NotFeasible(Exception):
    """One specific constraint failed for the candidate being evaluated."""


def require(ok, why):
    if not ok:
        raise NotFeasible(why)


def ceiling(rows):
    if len(rows) < MIN_SAMPLE:
        return 0
    return sorted(rows)[ceil(len(rows) * 0.80) - 1]


class History:
    """Use completed site work and directed travel observations in this workspace."""

    def __init__(self, ws, points, enabled):
        self.enabled = enabled
        self.service = defaultdict(list)
        self.travel = defaultdict(list)
        self.proof = []
        if not enabled:
            return
        history = (
            RoadStop.objects.filter(
                workspace=ws,
                state="complete",
                run__state__in=["complete", "closed"],
                place_id__in=points,
            )
            .filter(Q(road__origin_id__in=points) | Q(kind__in=["pickup", "drop"]))
            .select_related("road", "run__shift__power", "order")
            .order_by("-departed", "-pk")[:5000]
        )
        for h in history:
            if not h.arrived or not h.departed or h.departed < h.arrived:
                continue
            samples = []
            if (
                h.order_id
                and h.started
                and h.arrived <= h.started < h.departed
                and h.kind in ("pickup", "drop")
            ):
                key = h.place_id, h.kind, h.order.category
                duration = roster.minutes(h.departed - h.started)
                if len(self.service[key]) < 60 and 0 < duration <= 1440:
                    self.service[key].append(duration)
                    samples.append(("work", duration))
            drive = h.details.get("observed_drive")
            if h.road_id and isinstance(drive, int) and 0 < drive <= 2880:
                key = h.road.origin_id, h.place_id, h.run.shift.power.kind
                if len(self.travel[key]) < 60:
                    self.travel[key].append(drive)
                    samples.append(("drive", drive))
            if samples:
                self.proof.append((h.pk, h.version, samples))

    def estimates(self, values, standard):
        return max(standard, ceiling(values)), len(values)

    def road(self, edge, power):
        return self.estimates(self.travel[edge.origin_id, edge.destination_id, power], edge.drive)

    def stop(self, r, pickup):
        if pickup:
            return self.estimates(self.service[r.loading_id, "pickup", r.category], r.load_time)
        return self.estimates(self.service[r.unloading_id, "drop", r.category], r.unload_time)


def shift_budget(s, omit=None):
    """One active reservation. A later trip starts from the last proven end point."""
    runs = RoadRun.objects.filter(shift=s).exclude(pk=omit)
    ensure(not runs.exclude(state__in=END_STATES).exists(), "已有未结束的出车计划。")
    completed = list(runs.filter(state__in=["complete", "closed"]).order_by("ended"))
    km = sum((Decimal(r.snapshot.get("actual_km", str(r.km))) for r in completed), ZERO)
    minutes = sum(x.drive for x in completed)
    continuous = 0
    if s.state == ACTIVE:
        ensure(s.activity != "drive", "请先完成在途行驶登记。")
        actual = roster.elapsed(s, s.last_at)
        minutes = max(minutes, actual["driven"] + actual["shared"])
        continuous = max(roster.elapsed(s, s.last_at, segments=True).values())
    return km, minutes, continuous, completed[-1] if completed else None


def vehicle_bounds(shift):
    unit = shift.load_unit
    power = shift.power
    capacity = unit.capacity
    if shift.trailer:
        capacity = min(capacity, power.capacity - unit.tare)
    return capacity, max(x.overall for x in shift.units), sum(x.tare for x in shift.units)


def load_size(r):
    return ZERO if r.chassis_id else r.gross


def transport(r, s, matrix):
    u = s.load_unit
    require(
        r.category in s.categories and r.category in matrix.categories, "货类超出班次或路段范围"
    )
    if r.outbound_id:
        require(
            r.outbound.vehicle.strip().casefold() == s.power.registration.casefold(),
            "出库指定车牌不符",
        )
    if r.chassis_id:
        require(r.chassis_id == s.trailer_id, "指定底盘不符")
        return
    if r.container_id:
        require(u.kind == "chassis" and r.equipment in u.sizes, "箱型与底盘不符")
        return
    require(
        u.kind != "chassis" and (not r.configuration or r.configuration == u.configuration),
        "货厢要求不符",
    )
    if u.configuration in ("tank", "bulk", "special"):
        require(r.configuration == u.configuration, "专用车须明确车身要求")
    if r.length:
        require(
            r.length <= u.length and r.width <= u.width and r.height <= u.height, "最大件尺寸超限"
        )
    if r.low is not None:
        require(u.low is not None and max(u.low, r.low) <= min(u.high, r.high), "车辆温控范围不符")


def combine(r, onboard, unit):
    if not onboard:
        return
    require(not r.exclusive and not any(x.exclusive for x in onboard), "要求独占车辆")
    require(unit.configuration not in ("bulk", "tank", "special"), "专用车不拼载")
    categories = {r.category, *(x.category for x in onboard)}
    if not categories <= STANDARD_POOL:
        require(
            len(categories) == 1 and not (categories & (set(REVIEWED) - {"cold"})),
            "货类不可自动拼载",
        )
    if r.low is not None or any(x.low is not None for x in onboard):
        group = [r, *onboard]
        require(all(x.low is not None for x in group), "有温控与无温控要求不可混装")
        require(
            max(unit.low, *(x.low for x in group)) <= min(unit.high, *(x.high for x in group)),
            "温区无交集",
        )


def deadline(windows, at, service):
    delta = service * MINUTES
    for lo, hi in windows:
        start = max(at, lo)
        end = start + delta
        if end <= hi:
            return start, end, int((hi - end) // MINUTES)
    raise NotFeasible("到达后无法在时间窗内完成")


def validated(r):
    op.validate(r)
    if r.previous_id and r.previous.state == "complete":
        ensure(
            r.previous.disposition in ("signed", "handed")
            and r.previous.accepted == r.previous.packages,
            "上段结果有待处理。",
        )
    return op.windows(r)


@dataclass(slots=True)
class Visit:
    code: int
    site: object
    edge: object
    drive: int
    pause: int
    arrival: object
    work: object
    end: object
    weight: Decimal
    volume: Decimal
    pallets: int
    traffic: int
    history: int
    slack: int
    empty: bool

    @property
    def kind(self):
        return ("pickup" if self.code > 0 else "drop") if self.code else "base"

    def dump(self):
        return dict(
            place_id=self.site.pk,
            order_id=abs(self.code) or None,
            road_id=self.edge.pk if self.edge else None,
            kind=self.kind,
            km=num(self.edge.km) if self.edge else "0",
            drive=self.drive,
            pause=self.pause,
            arrival=self.arrival.isoformat(),
            work=self.work.isoformat(),
            end=self.end.isoformat(),
            weight=num(self.weight),
            volume=num(self.volume),
            pallets=self.pallets,
            details={
                "slack": self.slack,
                "empty": self.empty,
                "drive_samples": self.traffic,
                "work_samples": self.history,
            },
        )


@dataclass(slots=True)
class Tour:
    place: object
    at: object
    continuous: int
    sequence: tuple = ()
    covered: frozenset = frozenset()
    load: frozenset = frozenset()
    stops: tuple = ()
    drive: int = 0
    pause: int = 0
    waiting: int = 0
    slack: int = 100000
    weight: Decimal = ZERO
    volume: Decimal = ZERO
    pallets: int = 0
    peak: Decimal = ZERO
    km: Decimal = ZERO
    empty: Decimal = ZERO
    toll: Decimal = ZERO
    cost: Decimal = ZERO


class Vehicle:
    def __init__(self, ctx, row, now, *, replay=None):
        self.ctx = ctx
        self.data = row
        self.s = s = row["shift"]
        self.origin = row["origin"]
        self.destination = row["destination"]
        self.start = row["depart"].astimezone(UTC)
        self.matrix = ctx.matrix
        self.finish = min(s.end, ctx.matrix.end)
        ensure(s.state in roster.BOOKED and not s.flagged, "班次存在异常或已结束。")
        ensure(
            s.start <= self.start < self.finish and ctx.matrix.start <= self.start,
            "出发不在班次与路段有效期内。",
        )
        ensure(not s.last_at or s.last_at <= self.start, "出发早于班次已登记时间。")
        ensure(self.start >= now, "出发时间已过，请重新选择。")
        ensure(s.power.kind in ctx.matrix.classes, "路段不适用该车型。")
        self.evidence = roster.verify(s)
        self.capacity, self.height, self.tare = vehicle_bounds(s)
        ensure(self.capacity > 0, "挂具自重超过牵引限制。")
        self.unit = s.load_unit
        self.classes = s.power.kind
        self.countries = set(s.countries)
        if replay is None:
            used, drove, continuous, prior = shift_budget(s)
        else:
            used, drove, continuous, prior = replay
        if prior:
            ensure(
                prior.ended
                and prior.ended <= self.start
                and self.origin.pk == prior.destination_id,
                "请与上一运次结束地点和时刻衔接。",
            )
        self.km = s.km - used
        self.drive = s.drive - drove
        self.initial = Tour(self.origin, self.start, continuous)
        self.allowed = {}
        self.edges = {}
        self.returns = places.ranges(self.destination, self.start, self.finish, 0)
        ensure(self.returns, "终点不在可用时段。")
        ensure(places.ranges(self.origin, self.start, self.start + MINUTES, 1), "起点尚未开放。")
        self.site(self.origin, self.tare)
        self.site(self.destination, self.tare)
        for k, r in ctx.jobs.items():
            try:
                if chosen := ctx.pinned.get(k):
                    require(chosen == s.pk, "指定其他班次")
                transport(r, s, ctx.matrix)
                self.site(r.loading, self.tare + load_size(r))
                self.site(r.unloading, self.tare + load_size(r))
                require(load_size(r) <= self.capacity, "超过净载重量")
                if not (r.container_id or r.chassis_id):
                    require(
                        r.volume <= self.unit.volume and r.pallets <= self.unit.pallets,
                        "单票容积或托位超限",
                    )
                self.allowed[k] = r
            except NotFeasible as ex:
                ctx.reason(k, s, str(ex))
        for key, edge in ctx.arcs.items():
            drive, count = ctx.history.road(edge, self.classes)
            self.edges[key] = (edge, drive, count, set(edge.countries) <= self.countries)

    def site(self, p, gross):
        require(p.place[:2] in self.countries, p.code + " · 不在班次地域")
        require(not p.classes or self.classes in p.classes, p.code + " · 车型不准入")
        require(not p.clearance or self.height <= p.clearance, p.code + " · 车辆超过场所限高")
        require(not p.gross or gross <= p.gross, p.code + " · 超过场所限重")

    def extend(self, t, code, *, way=None):
        r = self.allowed.get(abs(code))
        finish = code == 0 and not way
        pickup = code > 0
        if way:
            site = way[0]
        elif finish:
            require(not t.load, "尚有货物未交付")
            site = self.destination
        elif pickup:
            require(r and r.pk not in t.load and r.pk not in t.covered, "不可重复提货")
            require(not r.previous_id or r.previous_id not in t.load, "上段尚未交接")
            combine(r, [self.allowed[k] for k in t.load], self.unit)
            site = r.loading
        else:
            require(r and r.pk in t.load, "先提后送")
            site = r.unloading
        edge = None
        drive = traffic = pause = service = history = 0
        km = t.km
        empty = t.empty
        toll = t.toll
        continuous = t.continuous
        if site.pk != t.place.pk:
            pair = t.place.pk, site.pk
            if pair not in self.edges:
                raise NotFeasible("缺少已核准路段 " + t.place.code + " → " + site.code)
            edge, drive, traffic, legal = self.edges[pair]
            require(legal, "途经地域超出班次")
            require(edge.clearance >= self.height, "路段限高不足")
            require(edge.gross >= self.tare + t.weight, "路段总重超限")
            require(drive <= self.s.rule.continuous, "路段超过连续驾驶上限，需核实途中休息地点")
            km += edge.km
            toll += edge.toll
            if not t.load:
                empty += edge.km
            require(km <= self.km, "超出可用里程")
            require(t.drive + drive <= self.drive, "超出可用驾驶时间")
            if continuous + drive > self.s.rule.continuous:
                pause = self.s.rule.pause
                continuous = 0
        arrival = t.at + (drive + pause) * MINUTES
        require(arrival <= self.finish, "超出班次或路段数据时效")
        covered = t.covered
        load = t.load
        weight = t.weight
        volume = t.volume
        pallets = t.pallets
        if way:
            _, windows, service = way
        elif finish:
            windows = self.returns
        else:
            windows = self.ctx.windows[code]
            service, history = self.ctx.durations[code]
            if pickup:
                load = t.load | {r.pk}
                weight += load_size(r)
                volume += r.volume
                pallets += r.pallets
                require(weight <= self.capacity, "拼载净重超限")
                if not r.container_id:
                    require(
                        volume <= self.unit.volume and pallets <= self.unit.pallets,
                        "拼载容积或托位超限",
                    )
            else:
                load = t.load - {r.pk}
                covered = t.covered | {r.pk}
                weight -= load_size(r)
                volume -= r.volume
                pallets -= r.pallets
        self.site(site, self.tare + max(t.weight, weight))
        work, end, slack = deadline(windows, arrival, service)
        require(end <= self.finish, "超出班次或路段数据时效")
        slack = min(slack, (self.finish - end) // MINUTES)
        visit = Visit(
            code,
            site,
            edge,
            drive,
            pause,
            arrival,
            work,
            end,
            weight,
            volume,
            pallets,
            traffic,
            history,
            slack,
            not t.load,
        )
        minutes = roster.minutes(end - self.start)
        cost = (
            self.data["fixed"]
            + self.data["per_km"] * km
            + self.data["hourly"] * minutes / 60
            + toll
        )
        return Tour(
            site,
            end,
            continuous + drive,
            t.sequence + (code,),
            covered,
            load,
            t.stops + (visit,),
            t.drive + drive,
            t.pause + pause,
            t.waiting + roster.minutes(work - arrival),
            min(t.slack, slack),
            weight,
            volume,
            pallets,
            max(t.peak, weight),
            km,
            empty,
            toll,
            cash(cost, self.matrix.currency) if finish else cost,
        )

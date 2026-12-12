# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Sales capacity on each port pair. Standby volume never authorizes loading."""

from collections import defaultdict
from decimal import Decimal
from itertools import combinations

from ..boards.forms import count, number
from ..boards.freight import amount_text as fmt
from ..boards.freight import ensure
from ..movement import CONTAINERS, REVIEWED
from .models import ACTIVE, OCCUPIED

MEASURES = {
    "teu": "标准箱 TEU|TEU",
    "kg": "重量 kg|Weight kg",
    "cube": "体积 m³|Cube m³",
    "plugs": "冷藏插座|Reefer plugs",
    "area": "占用面积 m²|Deck m²",
}
KINDS = {
    "box": "箱货|Container",
    "break": "件杂|Breakbulk",
    "roro": "滚装|Ro-Ro",
    "bulk": "干散|Dry bulk",
    "liquid": "液散|Liquid bulk",
}
QUEUED = ("wait", "standby")
ORDER = {"1": "优先|Priority", "2": "常规|Regular", "3": "备选|Flexible"}
METHODS = {
    "service": "优先保障高优先级|Priority first",
    "count": "尽量多接单|Most requests",
    "use": "提高分段利用|Use available space",
}
LOT_STATES = {
    "wait": "候补|Waiting",
    "standby": "有条件超订|Standby",
    "accepted": "已接单|Accepted",
    "loaded": "已装|Loaded",
    "unloaded": "已卸|Discharged",
    "delivered": "已交接|Delivered",
    "void": "已取消|Cancelled",
    "rolled": "已改船|Rolled",
    "declined": "已拒绝|Declined",
}
SAILINGS = {
    "draft": "编制中|Draft",
    "published": "已发布|Published",
    "sailing": "在航|Sailing",
    "complete": "航次完成|Complete",
    "cancelled": "已取消|Cancelled",
}
CALLS = {
    "planned": "待到港|Planned",
    "arrived": "已到港|Arrived",
    "alongside": "已靠泊|Alongside",
    "operations": "作业中|Working",
    "completed": "已完工|Finished",
    "sailed": "已离港|Sailed",
    "omitted": "跳港|Omitted",
}
ROUTE = "liner-voyages"
LOTS = "carrier-bookings"
PORTS = "port-calls"


def dimensions(limit=False):
    specs = []
    for k, v in MEASURES.items():
        kw = {"required": False} if limit else ({} if k in ("kg", "cube") else {"default": 0})
        if k == "plugs":
            specs.append(count(k, v, 0, 100000, **kw))
        else:
            specs.append(
                number(
                    k,
                    v,
                    0 if limit or k not in ("kg", "cube") else "0.001",
                    hi="999999999999.999",
                    **kw,
                )
            )
    return specs


def extract(d):
    values = {}
    for key in MEASURES:
        n = d.pop(key)
        if n is not None:
            values[key] = fmt(n)
    ensure(values, "请至少提供一项舱额。")
    return values


def profile(data):
    cargo = data["kind"]
    unit = data["equipment"]
    qty = data["quantity"]
    power = data["plugs"]
    area = data["area"]
    if cargo == "box":
        ensure(unit in CONTAINERS, "请指定实际箱型。")
        ensure(0 <= power <= qty, "插座数量与箱数不符。")
        ensure(unit.endswith("RF") or not power, "仅冷藏箱可申请插座。")
        ensure(
            not unit.endswith("RF") or power == qty or data["special"],
            "非通电冷藏箱请登记设备使用依据。",
        )
        ensure(data["teu"] > 0, "箱货需按合同登记占用的标准箱数。")
    else:
        ensure(not unit and not data["teu"] and not power, "非箱货请勿填写箱型、标准箱数或插座。")
        equipment = {"roro": "RORO", "bulk": "BULK", "break": "BREAK", "liquid": "BULK"}
        data["equipment"] = equipment[cargo]
        ensure(cargo != "roro" or area > 0, "滚装需填占用面积。")
    if data["category"] in REVIEWED:
        ensure(data["special"], "特殊货物请核对承运条件并记录审批依据。")
    data["demand"] = extract(data)


def applies(rule, r):
    return (
        (not rule.port or rule.port == r.origin.port)
        and (not rule.country or rule.country == r.origin.port[:2])
        and (not rule.kind or rule.kind == r.kind)
        and (not rule.customer_id or rule.customer_id == r.customer_id)
        and (not rule.principal_id or rule.principal_id == r.principal_id)
    )


def candidates(v):
    return (
        v.lots.filter(state__in=ACTIVE)
        .select_related("principal", "customer", "origin", "destination", "booking__consol")
        .order_by("priority", "created_at", "pk")
    )


class Capacity:
    """Sparse independent limits for each segment, sales group and resource."""

    def __init__(self, voyage, ignore=None):
        self.voyage = voyage
        self.calls = list(voyage.calls.order_by("seq"))
        self.bands = list(voyage.limits.filter(retired="").order_by("pk"))
        self.bounds = {}
        self.names = {0: "整船|Vessel"}
        self.used = defaultdict(Decimal)
        self.standby = defaultdict(Decimal)
        self.queue = []
        self.accepted = []
        for s in self.calls[:-1]:
            for key, value in voyage.capacity.items():
                self.bounds[(s.seq, 0, key)] = Decimal(value)
        for t in self.bands:
            self.names[t.pk] = [t.title] * 2
            for n in range(t.first, t.last):
                for k, value in t.bounds.items():
                    self.bounds[(n, t.pk, k)] = Decimal(value)
        for r in candidates(voyage):
            if r.pk == ignore:
                continue
            if r.state in QUEUED:
                self.queue.append(r)
            if r.state == "wait":
                continue
            if r.state in OCCUPIED:
                self.accepted.append(r)
            target = self.standby if r.state == "standby" else self.used
            for key, value in self.vector(r).items():
                target[key] += value

    def vector(self, r):
        result = {}
        for band in [None, *self.bands]:
            if band and not applies(band, r):
                continue
            for idx in range(r.origin.seq, r.destination.seq):
                for k, v in r.demand.items():
                    key = (idx, band.pk if band else 0, k)
                    if key in self.bounds and Decimal(v):
                        result[key] = Decimal(v)
        return result

    def ceiling(self, key):
        return self.bounds[key] * (100 + self.voyage.overbook) / 100

    def failures(self, r, standby=False):
        issues = []
        for (seq, band, k), value in self.vector(r).items():
            key = (seq, band, k)
            free = self.bounds[key] - self.used[key]
            total = self.ceiling(key) - self.used[key] - self.standby[key]
            left = total if standby else min(free, total)
            if value > left:
                issues.append(
                    dict(
                        seq=seq,
                        band=band,
                        key=k,
                        need=fmt(value),
                        left=fmt(left),
                        gap=fmt(value - left),
                    )
                )
        return issues

    def snapshot(self):
        rows = []
        for (i, b, k), cap in self.bounds.items():
            key = (i, b, k)
            held = self.used[key]
            pending = self.standby[key]
            rows.append(
                dict(
                    seq=i,
                    band=b,
                    key=k,
                    cap=fmt(cap),
                    accepted=fmt(held),
                    standby=fmt(pending),
                    free=fmt(cap - held),
                    allowance=fmt(self.ceiling(key) - held - pending),
                )
            )
        return rows

    def verify(self):
        for k, cap in self.bounds.items():
            ensure(
                self.used[k] <= cap and self.used[k] + self.standby[k] <= self.ceiling(k),
                "该限额会低于已接单或已授权超订的占用量。",
            )

    def solutions(self, queue, method):
        # A standby request already consumes the soft limit. Accepting it adds physical
        # usage but must never consume that second limit twice.
        cost = {}
        free = {}
        score = {}
        valid = []
        for r in queue:
            vec = self.vector(r)
            consumption = {}
            occupied = Decimal(0)
            for k, v in vec.items():
                free[(k, 0)] = self.bounds[k] - self.used[k]
                consumption[(k, 0)] = v
                if r.state != "standby":
                    free[(k, 1)] = self.ceiling(k) - self.used[k] - self.standby[k]
                    consumption[(k, 1)] = v
                if not k[1] and self.bounds[k]:
                    occupied += v / self.bounds[k]
            if any(v > free[k] for k, v in consumption.items()):
                continue
            cost[r.pk] = consumption
            score[r.pk] = occupied
            valid.append(r)

        def rank(plan):
            priority = tuple(sum(r.priority == t for r in plan) for t in range(1, 4))
            seats = sum(score[r.pk] for r in plan)
            goals = {
                "count": (len(plan), priority, seats),
                "service": (priority, len(plan), seats),
                "use": (seats, priority, len(plan)),
            }
            return (*goals[method], -sum(r.pk for r in plan))

        def fit(rows, strict):
            used = defaultdict(Decimal)
            result = []
            for r in rows:
                row = cost[r.pk]
                if all(used[k] + v <= free[k] for k, v in row.items()):
                    result.append(r)
                    for k, v in row.items():
                        used[k] += v
                elif strict:
                    return []
                if len(result) >= 100:
                    break
            return result

        top = []
        exact = len(valid) <= 12 and sum(len(z) for z in cost.values()) <= 2000

        def push(rows):
            if rows and rows not in top:
                top.append(rows)
                top.sort(key=rank, reverse=True)
                del top[3:]

        if exact:
            for n in range(1, len(valid) + 1):
                for combo in combinations(valid, n):
                    push(fit(combo, True))
        else:
            for rows in (
                valid,
                sorted(valid, key=lambda r: score[r.pk]),
                sorted(valid, key=lambda r: -score[r.pk]),
                sorted(valid, key=lambda r: (r.priority, -score[r.pk])),
                sorted(valid, key=lambda r: (r.state != "standby", r.priority)),
            ):
                push(sorted(fit(rows, False), key=lambda r: r.pk))
        return top, exact

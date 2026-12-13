# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Service windows are local wall times. Booking constraints use elapsed UTC time."""

import re
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from ..access import LEADS, revise
from ..boards.base import command, group, label, link, page, register, state, table
from ..boards.forms import (
    Lookup,
    area,
    choice,
    code,
    count,
    day,
    flag,
    lines,
    location,
    number,
    proof,
    ref,
    text,
)
from ..boards.freight import amount_text as num
from ..boards.freight import ensure, qty
from ..regions import TIME_ZONES
from ..warehouse import common as storage
from . import common as c
from .models import RoadClosure, RoadPlace

PLACES = "road-places"
TYPES = {
    "customer": "客户|Customer",
    "factory": "工厂|Factory",
    "warehouse": "仓库|Warehouse",
    "port": "码头|Marine terminal",
    "airport": "航空货站|Air terminal",
    "depot": "堆场|Depot",
    "rail": "铁路场站|Rail ramp",
    "river": "内河泊位|River terminal",
    "hub": "中转|Hub",
    "crossing": "口岸|Crossing",
    "base": "停车场|Vehicle depot",
    "other": "其他|Other",
}
DAYS = {
    str(i + 1): f"周{k}|{en}"
    for i, (k, en) in enumerate(
        zip("一二三四五六日", ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"), strict=True)
    )
}
LOCATIONS = Lookup(
    RoadPlace,
    ("number", "name", "code", "place", "address"),
    lambda p: f"{p.code} · {p.name} · {p.place}",
    {"state": "active"},
)


def addr(p):
    return link(p, PLACES, "code", p.name)


def closed(p, day):
    return any(not x.reason and x.start <= day <= x.end for x in p.closures.all())


def at(p, t):
    return t.astimezone(ZoneInfo(p.zone)).isoformat(timespec="minutes")


def position(v):
    ensure(re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]|24:00", v), "请使用当地时间 HH:MM。")
    return int(v[:2]) * 60 + int(v[-2:])


def schedule(data):
    slots = sorted(data, key=lambda x: (x["weekday"], x["opens"]))
    last = {}
    for slot in slots:
        start, end = position(slot["opens"]), position(slot["closes"])
        key = slot["weekday"]
        ensure(
            start < end and start >= last.get(key, 0), "场所营业时间有重叠或跨日，请按自然日拆分。"
        )
        last[key] = end
    return slots


def boundary(day, minutes, zone, opening):
    naive = datetime.combine(day, time.min) + timedelta(minutes=minutes)
    # For a wall time repeated at a clock change, never widen the agreed window.
    choices = [naive.replace(tzinfo=zone, fold=i).astimezone(UTC) for i in (0, 1)]
    return (max if opening else min)(choices)


def ranges(p, early, late, minutes):
    ensure(
        early < late and late - early <= timedelta(days=62),
        "请核对收发时段，单个窗口不超过 62 天。",
    )
    ensure(
        p.state == "active" and (not p.warehouse_id or p.warehouse.state == "open"),
        p.code + " · 场所或仓库已停用。",
    )
    zone = ZoneInfo(p.zone)
    first, last = early.astimezone(zone).date(), late.astimezone(zone).date()
    duty = timedelta(minutes=minutes)
    early, late = early.astimezone(UTC), late.astimezone(UTC)
    result = []
    closures = [(x.start, x.end) for x in p.closures.all() if not x.reason]
    for index in range((last - first).days + 1):
        date = first + timedelta(days=index)
        if any(a <= date <= b for a, b in closures):
            continue
        slots = (
            [
                (position(x["opens"]), position(x["closes"]))
                for x in p.hours
                if x["weekday"] == str(date.isoweekday())
            ]
            if p.hours
            else [(0, 1440)]
        )
        for start, end in slots:
            lo = max(early, boundary(date, start, zone, True))
            hi = min(late, boundary(date, end, zone, False))
            if lo >= hi:
                continue
            if result and result[-1][1] == lo:
                result[-1] = (result[-1][0], hi)
            else:
                result.append((lo, hi))
    return [(lo, hi) for lo, hi in result if lo + duty <= hi]


def slots(p, early, late, minutes, appointment):
    spans = ranges(p, early, late, minutes)
    ensure(spans, p.code + " · 未找到满足作业时长的营业时段。")
    ensure(not p.appointment or appointment, p.code + " · 须提供已确认预约编号。")
    return spans


def impacted(board, p):
    from .cartage import recheck

    recheck(board, p)
    from .plans import impacted as route_change

    route_change(board, p)
    from ..yard import bookings

    bookings.impacted(board, p)


@register
class Places(c.RoadBoard):
    model = RoadPlace
    slug = PLACES
    title = "取送场所|Pickup and delivery sites"
    subtitle = "核实当地收发时间、车辆限制、预约和进出要求。|Manage site hours, limits, bookings and access instructions."
    noun = "场所|Site"
    states = c.ACTIVE
    read = (*c.INSPECT, c.Role.OPS, c.Role.WAREHOUSE, c.Role.SERVICE)
    write = c.MOVES
    search = ("number", "name", "code", "address", "warehouse__code", "place")
    filters = {"warehouse": "warehouse_id", "kind": "kind", "place": "place"}
    select = ("warehouse",)
    columns = [
        "场所|Site",
        "类型|Type",
        "地点|Location",
        "时区|Time zone",
        "预约|Booking",
        "状态|Status",
    ]

    def row(self, r):
        return [
            addr(r),
            label(TYPES[r.kind]),
            r.place,
            r.zone,
            r.appointment,
            state(r.state, c.ACTIVE),
        ]

    def headline(self, r):
        return r.code + " · " + r.name

    def display(self, r):
        return page(
            group(
                "到访资料|Site instructions",
                [
                    ("地址|Address", r.address),
                    ("类型|Type", label(TYPES[r.kind])),
                    ("地点|Location", r.place),
                    ("仓库|Warehouse", storage.at_site(r.warehouse) if r.warehouse_id else ""),
                    ("联系人|Contact", r.contact),
                    ("作业要求|Instructions", r.instructions),
                    ("时区|Zone", r.zone),
                    ("位置|Coordinates", num(r.lat) + " · " + num(r.lon)),
                    ("围栏半径 m|Geofence m", r.radius),
                    ("净高限制 m|Clearance m", num(r.clearance)),
                    ("总重限制 kg|Gross limit kg", num(r.gross)),
                    ("需要预约|Appointment required", r.appointment),
                    ("申请依据|Evidence", r.evidence),
                    ("变更|Change", r.reason),
                ],
            ),
            table(
                "允许动力车型|Allowed power units",
                ["类型|Class"],
                [[label(c.POWER[k])] for k in r.classes],
            ),
            table(
                "营业时间（当地）|Local opening hours",
                ["星期|Weekday", "开始|Opens", "结束|Closes"],
                [[label(DAYS[x["weekday"]]), x["opens"], x["closes"]] for x in r.hours],
                "全周全天|Open 24 hours daily",
            ),
            table(
                "临时关闭|Closures",
                ["开始|First date", "截至|Through", "依据|Evidence", "撤回|Withdrawn"],
                [
                    [str(x.start), str(x.end), x.evidence, x.reason]
                    for x in r.closures.order_by("-start", "-pk")[:100]
                ],
            ),
            extra=dict(state=r.state, hours=r.hours),
        )

    @command(
        "new",
        "新建取送场所|Create site",
        [
            code("code", "场所代码|Site ID", 40),
            text("name", "名称|Name", 160),
            choice("kind", "类型|Facility", TYPES),
            location("place", "地点代码|Location"),
            text("address", "详细地址|Address", 400),
            choice("zone", "作业时区|Local time zone", {k: k for k in TIME_ZONES}),
            ref("warehouse", "关联在管仓库|Managed warehouse", storage.WAREHOUSES, False),
            text("contact", "现场联络|Contact", 150, False),
            area("instructions", "进场与交接要求|Instructions", 400),
            number("lat", "纬度|Latitude", "-90", "90", 6),
            number("lon", "经度|Longitude", "-180", "180", 6),
            count("radius", "位置核对半径 m|Check radius m", 10, 10000, default=150),
            qty("clearance", "允许外高 m|Max height m", required=False),
            qty("gross", "允许总重 kg|Gross limit kg", required=False),
            flag("appointment", "须提前预约|Appointment required"),
            lines(
                "classes",
                "允许动力车型|Allowed vehicles",
                [choice("kind", "类型|Class", c.POWER)],
                hi=len(c.POWER),
                default=[dict(kind=k) for k in c.POWER],
            ),
            flag("always", "全周全天开放|Always open"),
            lines(
                "hours",
                "每周营业时段|Weekly hours",
                [
                    choice("weekday", "星期|Day", DAYS),
                    text("opens", "开门 HH:MM|Opens HH:MM", 5),
                    text("closes", "关门 HH:MM|Closes HH:MM", 5),
                ],
                lo=0,
                hi=70,
                hint="按当地自然日填写。跨午夜请拆分，到午夜填 24:00。|Use local days. Split overnight intervals at 24:00.",
            ),
            proof("联系人、地点、限制核对|Source of site and access rules"),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        ensure(bool(d.pop("always")) != bool(d["hours"]), "请选择全周全天或填写营业时段。")
        if w := d["warehouse"]:
            ensure(
                d["kind"] == "warehouse" and w.place == d["place"] and w.zone == d["zone"],
                "关联仓库须核对类型、地点和时区。",
            )
        d.update(hours=schedule(d["hours"]), classes=c.unique(d["classes"], "kind"))
        return self.add(RoadPlace, "RP", **d)

    @command(
        "close",
        "临时关闭|Close for dates",
        [day("start", "当地开始日|First day"), day("end", "当地截止日|Through"), proof()],
    )
    def close(self, r, d):
        ensure(
            d["start"] <= d["end"]
            and not r.closures.filter(reason="", start__lte=d["end"], end__gte=d["start"]).exists(),
            "关闭日期不符或重叠。",
        )
        self.add(RoadClosure, place=r, actor=self.req.member, **d)
        impacted(self, r)

    @command(
        "reopen",
        "撤回关闭安排|Withdraw closure",
        [
            ref(
                "closure",
                "原关闭安排|Closure",
                Lookup(
                    RoadClosure,
                    ("evidence",),
                    lambda x: f"{x.start} → {x.end} · {x.evidence}",
                    lambda q, req, obj: q.filter(place=obj, reason=""),
                ),
            ),
            proof(),
        ],
        roles=LEADS,
    )
    def reopen(self, r, d):
        revise(d["closure"], reason=d["evidence"])
        impacted(self, r)

    @command(
        "block", "暂停接单|Suspend", [proof()], when=lambda r: r.state == "active", style="danger"
    )
    def block(self, r, d):
        revise(r, state="blocked", reason=d["evidence"])
        impacted(self, r)

    @command(
        "resume", "恢复接单|Restore", [proof()], when=lambda r: r.state == "blocked", roles=LEADS
    )
    def resume(self, r, d):
        revise(r, state="active", reason=d["evidence"])
        impacted(self, r)

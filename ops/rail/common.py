# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Shared vocabulary and scoped references for rail freight."""

from zoneinfo import ZoneInfo

from django.utils import timezone

from ..access import LEADS
from ..boards.base import Board, cell, group, link, route
from ..boards.forms import Lookup, choice, code, count, instant, lines, proof, text
from ..boards.freight import CATEGORIES, ensure
from ..controls.registers import REVIEW
from ..models import Role
from ..regions import TIME_ZONES
from .models import RailStation, RailWagon

OFFICE = (*LEADS, Role.DISPATCH, Role.OPS)
DISPATCH = (*LEADS, Role.DISPATCH)
STAFF = (*OFFICE, Role.CUSTOMS, Role.WAREHOUSE, Role.SERVICE)
READ = (*STAFF, Role.AUDITOR)
STATIONS = "rail-stations"
WAGONS = "rail-wagons"
RIGHTS = "wagon-rights"
TRAINS = "rail-trains"
BOOKINGS = "rail-orders"
NOTES = "rail-notes"

SERVICES = {
    "full": "整车|Wagonload",
    "part": "零担|Less than wagonload",
    "box": "集装箱|Container",
    "train": "整列|Block train",
    "transfer": "换装|Transloading",
    "interchange": "承运交接|Carrier interchange",
    "border": "口岸|Frontier",
    "road": "公路接驳|Truck transfer",
    "water": "水铁联运|Water interchange",
    "empty": "空车收发|Empty wagons",
    "siding": "专用线|Private siding",
}
SCHEMES = {
    "evn": "欧洲车辆号 EVN|European vehicle number",
    "mark": "北美报告标记及编号|North American mark and number",
    "local": "当地车号|Local registry",
}
TENURES = {
    "own": "自有|Owned",
    "lease": "租入|On hire",
    "rail": "承运方提供|Carrier supplied",
    "shipper": "货主提供|Shipper supplied",
    "pool": "联营|Pooled",
}
KINDS = {
    "van": "棚车|Boxcar",
    "reefer": "冷藏车|Refrigerated car",
    "open": "敞车|Gondola",
    "hopper": "漏斗车|Hopper",
    "tank": "罐车|Tank car",
    "flat": "平车|Flatcar",
    "well": "井式车|Well car",
    "auto": "汽车运输车|Autorack",
    "special": "专用车|Specialist",
}
EVENTS = {
    "receive": "接管|Taken over",
    "handover": "同站交接|Handed over",
    "release": "交还|Returned",
    "hold": "停用|Held",
    "resume": "恢复|Reinstated",
    "departure": "随车发出|Dispatched",
    "arrival": "抵站|At station",
    "couple": "编入|Marshalled",
    "detach": "摘下|Detached",
    "isolate": "分离暂存|Separated",
    "reverse": "始发退编|Returned at origin",
}
GAUGE = count("gauge", "轨距 mm|Track gauge mm", 1, 9999)
ZONE = choice("zone", "当地时区|Time zone", {x: x for x in TIME_ZONES})
CARGO = lines(
    "categories",
    "核准货类|Accepted cargo",
    [choice("category", "货类|Category", CATEGORIES)],
    hi=len(CATEGORIES),
    default=[dict(category="general")],
)
DECISION = [choice("decision", "复核决定|Decision", REVIEW), proof("核实依据|Evidence")]
AT = instant("at", "实际时间|Actual time")
REF = code("reference", "交接或回执号|Receipt reference", 100)
PARTY = text("counterparty", "接管人或责任方|Receiving party", 140)
TRACE = [AT, REF, PARTY, proof()]


class RailBoard(Board):
    read = READ
    write = OFFICE
    module = "rail"


def station_name(s):
    return s.network + " · " + s.code + " · " + s.name


def wagon_name(w):
    return w.serial + " · " + w.model + (" · " + w.station.code if w.station_id else "")


def station(s):
    return cell(s.code, route(STATIONS, s.pk), s.name + " · " + s.network) if s else ""


def wagon(w):
    return link(w, WAGONS, "serial", w.model)


STATION = Lookup(
    RailStation,
    ("number", "network", "code", "name", "place", "yard", "operator__name"),
    station_name,
    {"state": "active", "operator__active": True},
)
WAGON = Lookup(
    RailWagon,
    ("number", "serial", "owner__name", "model", "station__code"),
    wagon_name,
    lambda q, req, obj: q.filter(state="active", held=False).select_related("station", "owner"),
)


def local(station, at):
    return at.astimezone(ZoneInfo(station.zone))


def here(station, at):
    return local(station, at).strftime("%Y-%m-%d %H:%M %z") if at else ""


def valid_station(s, gauge=None, services=(), categories=()):
    ensure(s.state == "active" and s.operator.active, f"{s.code} · 场站或运营方未启用。")
    ensure(not gauge or gauge in s.gauges, f"{s.code} · 站点未登记该轨距。")
    ensure(set(services) <= set(s.services), f"{s.code} · 办理范围不符。")
    ensure(set(categories) <= set(s.categories), f"{s.code} · 未核准所选货类。")


def picked(rows, key):
    items = [x[key] for x in rows]
    ensure(len(set(items)) == len(items), "列表中有重复选择。")
    return items


def decisions(r):
    return group(
        "审核与依据|Approval",
        [
            ("提交人|Prepared by", r.author.user.username),
            ("申请依据|Source", r.evidence),
            ("复核人|Reviewed by", r.reviewer.user.username if r.reviewer_id else ""),
            ("决定|Decision", r.decision),
            ("撤销|Withdrawal", r.reason),
        ],
    )


def approved(r):
    return r.state == "active"


def pending(r):
    return r.state == "draft"


def chronological(at, last=None):
    ensure(at <= timezone.now() and (last is None or at >= last), "请依次登记已发生的时间。")


def train(t):
    return link(t, TRAINS, "service", t.number)

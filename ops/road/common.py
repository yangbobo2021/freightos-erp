# SPDX-FileCopyrightText: 2026 yangbobo2021
from zoneinfo import ZoneInfo

from django.utils import timezone

from ..access import LEADS
from ..boards.base import Board, link
from ..boards.forms import Lookup, choice, instant, lines, ref
from ..boards.freight import CATEGORIES, country, ensure
from ..models import Role
from .models import Fleet, RoadAsset, RoadDriver

DISPATCH = (*LEADS, Role.DISPATCH)
INSPECT = (*DISPATCH, Role.AUDITOR)
MOVES = (*DISPATCH, Role.OPS)
FLEETS = "fleets"
DRIVERS = "drivers"
VEHICLES = "road-assets"
CERTS = "fleet-rights"
SERVICES = "fleet-services"
ACTIVE = {"active": "启用|Active", "blocked": "暂停|Blocked"}
PROVIDERS = {"own": "自营|In-house", "contract": "外协|Subcontracted"}
POWER = {"van": "厢式车|Van", "rigid": "单体货车|Rigid truck", "tractor": "牵引车|Tractor"}
TOW = {"trailer": "挂车|Trailer", "chassis": "集装箱底盘|Container chassis"}
VEHICLE = {**POWER, **TOW}
BODY = {
    "box": "封闭|Closed body",
    "reefer": "温控|Refrigerated",
    "flat": "平板|Flatbed",
    "tank": "罐式|Tank",
    "bulk": "散货|Bulk",
    "container": "集装箱|Container",
    "prime": "牵引|Power unit",
    "special": "专用|Specialist",
}
PAPERS = {
    "operator": "承运准入|Operating authority",
    "insurance": "保障范围|Insurance",
    "driver": "驾驶资格|Driver authorisation",
    "asset": "设备准入|Equipment clearance",
}
GRANTS = {
    "draft": "待核实|Pending",
    "active": "已核实|Verified",
    "rejected": "已驳回|Rejected",
    "revoked": "已撤销|Revoked",
}
SERVICE_TYPES = {
    "repair": "故障停用|Defect",
    "service": "例行检修|Maintenance",
    "inspection": "定期检查|Inspection",
    "recall": "召回|Recall",
}
MAINTENANCE = {
    "planned": "计划中|Planned",
    "open": "停用中|Under service",
    "review": "待验收|Awaiting inspection",
    "closed": "已验收|Released",
    "void": "已取消|Cancelled",
}
ENERGY = {
    "diesel": "柴油 L|Diesel L",
    "petrol": "汽油 L|Petrol L",
    "electric": "电 kWh|Electricity kWh",
    "gas": "天然气 kg|Natural gas kg",
    "h2": "氢 kg|Hydrogen kg",
    "other": "其他|Other",
}
FLEET = ref(
    "fleet",
    "车队|Fleet",
    Lookup(
        Fleet,
        ("number", "code", "name", "partner__name"),
        lambda f: f.code + " · " + f.name,
        {"state": "active"},
    ),
)


def vehicles(*kinds, active=True):
    rules = {}
    if active:
        rules.update(state="active", fleet__state="active")
    if kinds:
        rules["kind__in"] = kinds
    return Lookup(
        RoadAsset,
        ("code", "registration", "fleet__code", "fleet__name", "number"),
        lambda x: f"{x.fleet.code} · {x.code} · {x.registration}",
        lambda q, req, obj: q.filter(**rules).select_related("fleet"),
    )


DRIVER = Lookup(
    RoadDriver,
    ("name", "code", "fleet__code", "number"),
    lambda x: f"{x.fleet.code} · {x.code} · {x.name}",
    lambda q, req, obj: q.filter(state="active", fleet__state="active").select_related("fleet"),
)


def site(fleet):
    return link(fleet, FLEETS, "code", fleet.name)


def plate(asset):
    return link(asset, VEHICLES, "registration", asset.code)


def name(driver):
    return link(driver, DRIVERS, "name", driver.code)


def local(fleet, at=None):
    return (at or timezone.now()).astimezone(ZoneInfo(fleet.zone)).date()


def subject(x):
    return x if isinstance(x, Fleet) else x.fleet


def unique(rows, key):
    items = [x[key] for x in rows]
    ensure(len(set(items)) == len(items), "请合并重复选项。")
    return items


def areas():
    return lines(
        "countries",
        "适用国家和地区|Operating territories",
        [country("country", "国家或地区|Country or territory")],
        hi=250,
    )


def goods():
    return lines(
        "categories",
        "准运货物范围|Cargo scope",
        [choice("category", "货类|Cargo type", CATEGORIES)],
        hi=len(CATEGORIES),
        default=[{"category": "general"}],
    )


def interval():
    return [instant("start", "开始|Start"), instant("end", "结束|End")]


class RoadBoard(Board):
    module = "road"
    write = DISPATCH
    read = INSPECT

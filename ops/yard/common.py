# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..access import LEADS
from ..boards.base import Board, label, link
from ..boards.forms import Lookup
from ..boards.freight import ensure
from ..models import Role
from ..movement import CONTAINERS
from ..road import common as truck
from .models import Yard, YardGrant

STORE = (*LEADS, Role.WAREHOUSE)
PLAN = (*STORE, Role.DISPATCH, Role.OPS)
FIELD = (*STORE, Role.GATE)
TEAM = (*PLAN, Role.AUDITOR, Role.SERVICE, Role.CUSTOMS)
INSPECT = (*TEAM, Role.GATE)
YARDS = "yards"
POINTS = "yard-points"
VISITS = "yard-visits"
ACTIVE = truck.ACTIVE
KINDS = {
    "cy": "集装箱堆场|Container yard",
    "cfs": "集装箱货运站|Container freight station",
    "air": "航空货站|Air terminal",
    "warehouse": "仓库场区|Warehouse yard",
    "rail": "铁路货场|Rail ramp",
    "cross": "越库中转|Cross dock",
    "depot": "空箱与维修场|Empty depot",
    "parking": "停车与设备寄存|Parking and storage",
    "multi": "综合场站|Multi-purpose terminal",
}
SERVICES = {
    "load": "提货|Pickup",
    "unload": "送货|Delivery",
    "both": "双向交接|Dual transaction",
    "drop": "甩挂或落箱|Equipment drop",
    "pull": "提箱或接挂|Equipment collection",
    "park": "停车|Parking",
    "weigh": "称重|Weighing",
    "strip": "拆箱|Stripping",
    "stuff": "装箱|Stuffing",
    "care": "清洗与检修|Maintenance",
}
FACILITIES = {
    "gate": "闸口|Gate",
    "dock": "月台|Dock",
    "scale": "地磅|Scale",
    "hold": "车辆待位|Vehicle staging",
    "park": "停车位|Parking stall",
    "pad": "交接作业位|Interchange pad",
    "stack": "堆位|Stack slot",
    "floor": "理货区|Cargo floor",
    "care": "检修位|Service bay",
    "wash": "清洗位|Wash bay",
}
DIRECTIONS = {"both": "双向|Both", "in": "进场|Inbound", "out": "出场|Outbound"}
CELLS = ("stack", "floor")
SIZES = {k: k for k in CONTAINERS}
YARD = Lookup(
    Yard,
    ("code", "number", "site__place", "site__name", "site__code"),
    lambda x: x.code + " · " + x.site.name,
    {"state": "active", "site__state": "active"},
)


def yard(r):
    return link(r, YARDS, "code", r.site.name)


def point(r):
    return link(r, POINTS, "code", r.area)


def visit(r):
    return link(r, VISITS)


def clerk(req):
    return req.member.role == Role.GATE


def allowed(q, req, key="yard_id"):
    if not clerk(req):
        return q
    sites = YardGrant.objects.filter(workspace=req.workspace, clerk=req.member, ended=None).values(
        "yard_id"
    )
    return q.filter(**{key + "__in": sites})


class YardBoard(Board):
    module = "yard"
    read = TEAM
    write = STORE


class FieldBoard(YardBoard):
    read = INSPECT
    yard_key = "yard_id"

    def __init__(self, request):
        super().__init__(request)
        if clerk(request):
            self.filters = {k: v for k, v in self.filters.items() if k in ("yard", "kind", "area")}

    def query(self):
        return allowed(super().query(), self.req, self.yard_key)


def text_list(keys, options):
    return label([" / ".join(options[k].split("|")[i] for k in keys) for i in (0, 1)])


def usable(site):
    ensure(
        site.state == "active"
        and site.site.state == "active"
        and (not site.operator_id or site.operator.active)
        and (not site.site.warehouse_id or site.site.warehouse.state == "open"),
        "场站、经营单位、场所或仓库已停用。",
    )


def actual(at, previous=None):
    ensure(
        at <= timezone.now() and (not previous or at >= previous), "实际时间超前或早于上一项记录。"
    )


def overlaps(start, end, lo, hi):
    return start < hi and end > lo


def blocked(p, start, end):
    return p.state != "active" or any(
        not x.revoked and overlaps(start, end, x.start, x.end) for x in p.blocks.all()
    )

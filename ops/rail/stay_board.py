# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import datetime

from ..access import FINANCE, LEADS
from ..boards.base import (
    command,
    external,
    group,
    label,
    link,
    note,
    page,
    register,
    stamp,
    state,
    table,
)
from ..boards.forms import Lookup, choice, code, instant, proof, ref, text
from ..boards.freight import PARTIES
from ..models import Container, Role
from . import common as c
from . import stays as a
from .models import RailStay, WagonEvent

READ = tuple(dict.fromkeys((*c.READ, *FINANCE, Role.PRICING)))
HINT = "装车选发车实绩，卸车或途中停留选到站，空车选接管或摘下。仅核实占用，费用按双方约定另核。|Choose departure for loading, arrival for unloading or a stop, receipt or detachment for empty cars. Review charges separately."
TIMES = [
    instant("eta", "首次预计到站|First estimated arrival", False),
    instant("interchange", "末次承运交接|Last interchange", False),
    instant("constructive", "待送时刻|Constructive placement", False),
    instant("notified", "待送通知时刻|Constructive placement notice", False),
    instant("ordered", "请求调入时刻|Ordered in", False),
    instant("placed", "实际送达时刻|Actual placement"),
]


def event_name(v):
    s = a.start_station(v)
    return " · ".join(
        [v.number, v.wagon.serial, s.code, c.EVENTS[v.kind].split("|")[0], c.here(s, v.at)]
    )


EVENT = Lookup(
    WagonEvent,
    ("number", "wagon__serial", "reference", "station__code", "origin__code"),
    event_name,
    lambda q, req, r: q.filter(kind__in=a.INTAKE).select_related("wagon", "station", "origin"),
)
BOX = Lookup(
    Container,
    ("code", "shipment__number"),
    lambda v: v.code + " · " + v.shipment.number,
    lambda q, req, r: (
        q.filter(returned=False, rail_lots__reason="").select_related("shipment").distinct()
    ),
)
SCOPE = [
    ref("event", "设备到发回执|Equipment event", EVENT),
    choice("purpose", "作业类型|Operation", a.PURPOSES),
    ref("box", "按箱计时才选|Container dwell only", BOX, False),
    ref("operator", "办理企业|Responsible operator", PARTIES),
    code("reference", "送达凭证号|Placement reference", 100),
    text("location", "作业点|Facility", 160),
    text("care", "代管或代收方|Care of", 160, False),
    text("region", "起运州或省|Origin state", 100, False),
    *TIMES,
    text("notification", "通知对象及凭据|Notice and recipient", 180, False),
    proof("交接及时间依据|Source evidence"),
]


def stay_register(*, wagon=None, order=None):
    rows = wagon.stays.all() if wagon else RailStay.objects.filter(shares__order=order)
    return table(
        "在站占用|Station dwell",
        [
            "记录|Stay",
            "设备|Unit",
            "站点|Station",
            "类型|Operation",
            "送达|Placed",
            "交还|Release",
            "进度|Status",
        ],
        [
            [
                link(r, a.SLUG),
                r.facts["device"],
                c.station(r.station),
                label(a.PURPOSES[r.purpose]),
                stamp(r.placed),
                stamp(r.ended),
                state(r.state, a.STATES),
            ]
            for r in rows.select_related("station").order_by("-entered")[:90]
        ],
    )


def timeline(r):
    return group(
        "在站交接|Placement",
        [
            ("车皮|Wagon", c.wagon(r.wagon)),
            ("班列|Train", c.train(r.call.train) if r.call_id else ""),
            ("站点|Station", c.station(r.station)),
            ("所在地时区|Local time zone", r.station.zone),
            ("设备|Equipment", r.facts["device"]),
            ("用途|Operation", label(a.PURPOSES[r.purpose])),
            ("到发事件|Source", r.event.number + " · " + r.event.reference),
            ("实绩时刻|Movement", c.here(r.station, r.event.at)),
            ("办理企业|Operator", external(r.operator, "customers", "name")),
            ("作业点|Facility", r.location),
            ("代管方|Care of", r.care),
            ("起运州省|Origin state", r.region),
            ("送达凭证|Reference", r.reference),
            *[(f.label, c.here(r.station, getattr(r, f.key))) for f in TIMES],
            ("通知依据|Notification", r.notification),
            ("交还|Release", c.here(r.station, r.ended)),
            ("登记人|Author", r.author.user.username),
            ("依据|Authority", r.evidence),
            ("撤销|Withdrawal", r.reason),
        ],
    )


def goods(r):
    return table(
        "实际车货与运单|Loads and notes",
        [
            "委托|Booking",
            "单票|Shipment",
            "运单|Waybill",
            "制单|Issued",
            "发站|Origin",
            "托运人|Consignor",
            "收货人|Consignee",
            "货批|Lot",
            "货物|Goods",
            "件数|Packages",
            "含箱 kg|Gross kg",
            "箱号|Container",
        ],
        [
            [
                item["order"],
                item["job"],
                item["bill"],
                item["issued"],
                item["origin"],
                item["consignor"],
                item["consignee"],
                item["mark"],
                " / ".join(item["goods"]),
                item["packages"],
                item["weight"],
                item["box"],
            ]
            for item in r.facts["cargo"]
        ],
    )


def estimate(r):
    model = r.forecast
    if model["count"] < 5:
        return group(
            "占用估计|Estimate",
            [("可比记录不足五次|Fewer than five comparable stays", model["count"])],
        )
    return group(
        "送达时的占用估计|Placement estimate",
        [
            ("同站同作业样本|Similar stays", model["count"]),
            ("中位数 分钟|Median minutes", model["median"]),
            ("第 80 百分位 分钟|P80 minutes", model["p80"]),
            ("建议关注时刻|Watch from", stamp(datetime.fromisoformat(model["watch"]))),
            ("实际用时 分钟|Actual minutes", a.elapsed(r.placed, r.ended) if r.ended else ""),
            (
                "参照记录及分钟数|Reference and minutes",
                " · ".join(k + " / " + str(n) for k, n in model["sources"]),
            ),
        ],
    )


def release_history(r):
    return table(
        "交还记录|Releases",
        [
            "登记单|ID",
            "凭据|Reference",
            "交还|Time",
            "接收方|Custodian",
            "依据|Evidence",
            "登记人|Author",
            "主管|Reviewer",
            "结论依据|Decision",
            "状态|Status",
        ],
        [
            [
                v.number,
                v.reference,
                stamp(v.at),
                v.counterparty,
                v.evidence,
                v.author.user.username,
                v.reviewer.user.username if v.reviewer_id else "",
                v.decision,
                state(v.state, a.END_STATES),
            ]
            for v in r.releases.select_related("author__user", "reviewer__user").order_by("-pk")
        ],
    )


@register
class Stays(c.RailBoard):
    read = READ
    model = RailStay
    slug = a.SLUG
    states = a.STATES
    title = "铁路在站占用|Rail placement"
    subtitle = "从到发实绩核实待送、通知、调入和交还。|Reconcile placement notices, orders and release with movements."
    noun = "占用记录|Stay"
    select = ("event", "wagon", "station", "box", "operator", "call__train", "author__user")
    columns = [
        "编号|Stay",
        "站点|Station",
        "设备|Equipment",
        "用途|Operation",
        "送达|Placed",
        "交还|Released",
        "状态|Status",
    ]
    search = (
        "number",
        "event__number",
        "station__code",
        "station__name",
        "wagon__serial",
        "box__code",
        "reference",
        "operator__name",
        "call__train__service",
        "shares__order__number",
    )
    filters = {
        "customer": ("operator_id", "shares__order__shipment__customer_id"),
        "shipment": "shares__order__shipment_id",
        "container": "box_id",
        "order": "shares__order_id",
        "station": "station_id",
        "wagon": "wagon_id",
    }

    def row(self, r):
        return [
            link(r, self.slug),
            c.station(r.station),
            r.facts["device"],
            label(a.PURPOSES[r.purpose]),
            stamp(r.placed),
            stamp(r.ended),
            state(r.state, self.states),
        ]

    def display(self, r):
        return page(
            timeline(r),
            estimate(r),
            goods(r),
            release_history(r),
            notes=[
                note(
                    "按送达前已交还、同企业、站点、车种、作业与设备类别的在站实绩估计，每个停靠最多一次。请按合同另行核实收费时间。|Estimated from prior verified stays with matching operator, station, car class, equipment and operation. Each call counts once. Verify charging terms separately."
                )
            ],
            extra=dict(
                state=r.state, entered=r.entered, ended=r.ended, facts=r.facts, forecast=r.forecast
            ),
        )

    @command("new", "登记在站占用|Record placement", SCOPE, create=True, style="primary", help=HINT)
    def create(self, r, d):
        return a.open_stay(self, d)

    @command(
        "release",
        "登记交还|Record release",
        c.TRACE,
        when=lambda r: r.state == "open",
        style="primary",
    )
    def release(self, r, d):
        a.confirm(self, r, d)

    @command(
        "review",
        "核实设备交还|Verify release",
        c.DECISION,
        roles=LEADS,
        when=lambda r: r.state == "review",
        style="primary",
    )
    def review(self, r, d):
        a.review(self, r, d)

    @command(
        "withdraw",
        "撤销占用记录|Void stay",
        [proof()],
        roles=LEADS,
        when=lambda r: r.state != "void",
        style="danger",
    )
    def withdraw(self, r, d):
        a.withdraw(self, r, d)

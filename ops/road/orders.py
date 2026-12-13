# SPDX-FileCopyrightText: 2026 yangbobo2021
from rest_framework.exceptions import ValidationError

from ..access import LEADS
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
from ..boards.forms import Lookup, area, choice, count, flag, instant, number, proof, ref, text
from ..boards.freight import CATEGORIES, JOBS, PARTIES, qty
from ..boards.freight import amount_text as num
from ..fulfilment.models import Fulfilment
from ..models import Container, Role
from ..movement import CONTAINERS
from . import cartage as action
from . import common as c
from . import intake, places, receipt_board
from .models import RoadOrder

CONTAINER = Lookup(
    Container,
    ("code", "shipment__number", "seal"),
    lambda x: x.code + " · " + x.shipment.number,
    lambda q, req, obj: q.filter(returned=False).select_related("shipment"),
)
OUT = Lookup(
    Fulfilment,
    ("number", "reference", "vehicle", "handover"),
    lambda x: f"{x.number} · {x.reference} · {x.vehicle}",
    lambda q, req, obj: q.filter(state__in=["ready", "sent"]),
)
PREVIOUS = Lookup(
    RoadOrder,
    ("number", "customer__name", "reference", "container__code"),
    lambda x: f"{x.number} · {x.reference} · {x.unloading.code}",
    lambda q, req, obj: q.exclude(state="void").select_related("unloading"),
)
TIME = [
    instant("ready", "提货开始|Pickup from"),
    instant("collect_by", "最晚完成提货|Pickup complete by"),
    count("load_time", "提货分钟|Pickup minutes", 1, 1440, default=30),
    text("pickup_ref", "提货预约号|Pickup appointment", 90, False),
    instant("due_from", "交付开始|Deliver from"),
    instant("due", "最晚完成交付|Delivery complete by"),
    count("unload_time", "交付分钟|Delivery minutes", 1, 1440, default=30),
    text("delivery_ref", "交付预约号|Delivery appointment", 90, False),
]
FORM = [
    ref("customer", "委托方|Customer", PARTIES),
    text("reference", "客户委托号|Reference", 120),
    choice("kind", "运输要求|Movement", action.KINDS),
    choice("purpose", "阶段|Phase", action.STAGES),
    count("priority", "优先级|Priority", 1, 9, default=5),
    ref("shipment", "关联单票|Shipment", JOBS, False),
    ref("outbound", "放行出库单|Released warehouse order", OUT, False),
    ref("previous", "上段委托|Previous handoff", PREVIOUS, False),
    ref("loading", "提货场所|Pick up", places.LOCATIONS),
    ref("unloading", "交付场所|Deliver to", places.LOCATIONS),
    *TIME,
    flag("exclusive", "独占车辆|Exclusive load"),
    text("goods", "货物或设备|Goods or equipment", 200),
    choice("category", "货类|Cargo", CATEGORIES, default="general"),
    count("packages", "件数|Packages"),
    qty("weight", "货重 kg（空箱填 0）|Cargo kg (0 if empty)", "0"),
    qty("volume", "体积 m³|Volume m³", "0"),
    count("pallets", "托盘位|Pallet spaces", 0, 9999, default=0),
    qty("length", "最大件长 m|Max length m", required=False),
    qty("width", "最大件宽 m|Max width m", required=False),
    qty("height", "最大件高 m|Max height m", required=False),
    choice("configuration", "指定车身要求|Required body", c.BODY, required=False),
    number("low", "最低 °C|Min °C", "-200", "200", 2, required=False),
    number("high", "最高 °C|Max °C", "-200", "200", 2, required=False),
    ref("container", "关联在用货柜|Active container", CONTAINER, False),
    choice("equipment", "海运箱型|Container size", {k: k for k in CONTAINERS}, required=False),
    qty("tare", "箱皮重 kg|Container tare kg", "0", default="0"),
    ref("chassis", "调配底盘|Chassis to reposition", c.vehicles("chassis"), False),
    area("clearances", "专项核准依据|Special cargo authority", 300),
    area("instructions", "给司机的要求|Driver instructions", 500),
    proof("委托与作业依据|Instruction and evidence"),
]


def handover(p, title, lo, hi, n, ref):
    return group(
        title,
        [
            ("场所|Site", places.addr(p)),
            ("地址|Address", p.address),
            ("地点|Location", p.place),
            ("当地时间|Local time", places.at(p, lo) + " → " + places.at(p, hi) + " · " + p.zone),
            ("预计分钟|Minutes", n),
            ("预约|Appointment", ref),
            ("现场联络|Contact", p.contact),
            ("说明|Access", p.instructions),
        ],
    )


def goods(r):
    return group(
        "货物及限制|Freight",
        [
            ("品名|Contents", r.goods),
            ("类别|Category", label(CATEGORIES[r.category])),
            ("独占|Exclusive", r.exclusive),
            ("托盘位|Pallets", r.pallets),
            (
                "最大件尺寸 m|Max dimensions m",
                " × ".join(map(num, (r.length, r.width, r.height))) if r.length else "",
            ),
            (
                "温度 °C|Temperature °C",
                num(r.low) + " – " + num(r.high) if r.low is not None else "",
            ),
            ("指定车身|Body", label(c.BODY[r.configuration]) if r.configuration else ""),
            ("箱型|Container size", r.equipment),
            ("箱皮重 kg|Tare kg", num(r.tare)),
            (
                "设备标识|Equipment",
                r.chassis.registration
                if r.chassis_id
                else r.container.code
                if r.container_id
                else "",
            ),
            ("要求|Instructions", r.instructions),
        ],
    )


def terms(r):
    from . import recovery

    return group(
        "委托与责任|Terms",
        [
            ("委托方|Customer", external(r.customer, "customers", "name")),
            ("委托号|Reference", r.reference),
            ("运输|Movement", label(action.KINDS[r.kind])),
            ("阶段|Phase", label(action.STAGES[r.purpose])),
            ("优先级|Priority", r.priority),
            ("单票|Shipment", external(r.shipment, "shipments") if r.shipment_id else ""),
            (
                "货柜|Container",
                external(r.container, "containers", "code") if r.container_id else "",
            ),
            ("出库指令|Warehouse order", link(r.outbound, "outbound") if r.outbound_id else ""),
            ("交接号|Handover", r.outbound.handover if r.outbound_id else ""),
            ("上段|Predecessor", link(r.previous, action.ORDERS) if r.previous_id else ""),
            ("专项依据|Special cargo evidence", r.clearances),
            ("依据|Evidence", r.evidence),
            ("变更|Change", r.reason),
            ("实收件数|Accepted", r.accepted),
            ("退回件数|Returned", r.returned),
            ("确认短少|Shortage", r.shortage),
            ("交付结果|Outcome", label(recovery.OUTCOMES[r.disposition]) if r.disposition else ""),
            ("实际提取|Collected", stamp(r.collected)),
            ("实际交接|Completed", stamp(r.completed)),
        ],
    )


def gaps(r):
    notes = []
    if r.state in action.TERMINAL:
        return notes
    try:
        action.validate(r)
    except ValidationError as exc:
        notes.append(
            note(
                str(exc.detail[0])
                + "|Site, shipment or cargo details changed. Review before dispatch.",
                "warning",
            )
        )
    if r.previous_id and r.previous.state != "complete":
        notes.append(note("须在上段交接完成后提货。|Pickup requires the prior handoff.", "warning"))
    if r.outbound_id and r.outbound.state != "sent":
        notes.append(
            note("须在仓库出库交接完成后提货。|Await warehouse handover before pickup.", "warning")
        )
    return notes


def trips(board, r):
    from . import dispatch, plans, routing

    return table(
        "运次交接|Trip history",
        [
            "运次|Trip",
            "站序|Stop",
            "作业|Task",
            "场所|Site",
            "预计到达|ETA",
            "实际到达|Arrived",
            "实交件数|Handed over",
            "确认|Confirmed",
            "状态|State",
        ],
        [
            [
                link(x.run, plans.RUNS) if board.req.member.role in c.INSPECT else x.run.number,
                x.sequence,
                label(routing.STOPS[x.kind]),
                places.addr(x.place),
                stamp(x.arrival),
                stamp(x.arrived),
                x.packages,
                stamp(x.handled),
                state(x.state, dispatch.STATES),
            ]
            for x in r.stops.select_related("place", "run").order_by("run_id", "sequence")
        ],
    )


def latest(r):
    return table(
        "时段和变更|Prior windows",
        [
            "动作|Change",
            "记录者|By",
            "原提货时间|Prior pickup",
            "原交付时间|Prior delivery",
            "说明|Evidence",
            "时间|At",
        ],
        [
            [
                label("撤销|Cancelled" if x.change == "void" else "改期|Rescheduled"),
                x.actor.user.username,
                stamp(x.before.get("ready")),
                stamp(x.before.get("due")),
                x.evidence,
                stamp(x.created_at),
            ]
            for x in r.revisions.select_related("actor__user").order_by("-pk")[:100]
        ],
    )


@register
class Orders(c.RoadBoard):
    model = RoadOrder
    slug = action.ORDERS
    module = "road"
    title = "取送与拖车委托|Road and drayage orders"
    subtitle = "核对提送窗口、分段交接、车身和柜货限制。|Verify pickup windows, handoffs and equipment requirements."
    noun = "提送委托|Road order"
    states = action.STATES
    read = (*c.INSPECT, Role.OPS, Role.WAREHOUSE, Role.SERVICE)
    write = c.MOVES
    select = action.JOINS
    search = (
        "number",
        "reference",
        "customer__name",
        "loading__code",
        "loading__name",
        "unloading__code",
        "unloading__name",
        "shipment__number",
        "container__code",
        "pickup_ref",
        "delivery_ref",
        "outbound__number",
    )
    filters = {
        "container": "container_id",
        "customer": "customer_id",
        "shipment": "shipment_id",
        "consol": "shipment__consol_id",
        "outbound": "outbound_id",
        "batch": "batch_id",
        "site": ("loading_id", "unloading_id"),
        "kind": "kind",
        "purpose": "purpose",
    }
    order = ("priority", "collect_by", "pk")
    columns = [
        "委托|Order",
        "类型|Type",
        "提送|Route",
        "件数|Pkgs",
        "总重 kg|Gross kg",
        "提货截止|Pick up by",
        "交付截止|Deliver by",
        "状态|Status",
    ]

    def row(self, r):
        return [
            link(r, self.slug, hint=r.reference),
            label(action.KINDS[r.kind]),
            r.loading.code + " → " + r.unloading.code,
            r.packages,
            num(r.gross),
            stamp(r.collect_by),
            stamp(r.due),
            state(r.state, self.states),
        ]

    def display(self, r):
        pickup = handover(
            r.loading, "提货|Pickup", r.ready, r.collect_by, r.load_time, r.pickup_ref
        )
        drop = handover(
            r.unloading, "交付|Delivery", r.due_from, r.due, r.unload_time, r.delivery_ref
        )
        return page(
            terms(r),
            pickup,
            drop,
            goods(r),
            table(
                "后续交接|Downstream orders",
                ["委托|Order", "状态|Status"],
                [
                    [link(x, self.slug), state(x.state, self.states)]
                    for x in r.onward.order_by("pk")
                ],
            ),
            trips(self, r),
            receipt_board.related(r) if self.req.member.role in receipt_board.ACCESS else None,
            latest(r),
            *intake.audit_source(self, r, FORM),
            notes=gaps(r),
            metrics=[
                ("件数|Packages", r.packages),
                ("货重 kg|Cargo kg", num(r.weight)),
                ("总重 kg|Gross kg", num(r.gross)),
                ("体积 m³|Volume m³", num(r.volume)),
            ],
            extra=dict(state=r.state, accepted=r.accepted, disposition=r.disposition),
            prints=[]
            if r.state == "void"
            else [
                dict(
                    title=["陆运交接要求", "Road instructions"],
                    code=r.number,
                    barcode=r.number,
                    sections=[pickup, drop, goods(r)],
                    footer=["仅供核对提送要求", "For checking transport requirements"],
                )
            ],
        )

    @command("new", "新建提送委托|Create road order", FORM, create=True, style="primary")
    def new(self, r, d):
        return action.create(self, d)

    @command(
        "interpret",
        "识别提送要求|Read instructions",
        intake.INPUT,
        roles=c.MOVES,
        preview=True,
        create=True,
        style="ai",
    )
    def interpret(self, r, d):
        return intake.preview(self, d, FORM)

    @command(
        "adopt",
        "核准并建提送委托|Confirm road order",
        [
            *intake.READ_ONLY,
            *FORM,
            area(
                "resolution",
                "差异和未识别内容核定记录|Resolution for conflicts and unread documents",
                500,
            ),
            flag("confirmed", "已逐项核对委托与原件|I verified the fields with the source"),
        ],
        create=True,
        roles=c.MOVES,
        style="hidden",
    )
    def adopt(self, r, d):
        return intake.adopt(self, d, FORM)

    @command(
        "teach",
        "核准地点记忆|Approve site alias",
        [
            choice("direction", "取送方向|Role", intake.ADDRESSES),
            text("alias", "地点原文|Exact original location", 200),
            text("code", "核准场所代码|Approved site code", 40),
            proof("客户地址核准依据|Authority for alias"),
        ],
        roles=LEADS,
        when=lambda r: r.state != "void" and bool(r.source.get("addresses")),
        help="仅作用于同客户和同方向。原始委托撤销后不再使用。|Applies to the same customer and direction. Cancelling the source retires this match.",
    )
    def teach(self, r, d):
        return intake.teach(self, r, d)

    def time_fields(self, r):
        from dataclasses import replace

        return [
            *[replace(x, default=getattr(r, x.key)) for x in TIME],
            proof("改期依据|Reason for change"),
        ]

    @command("retime", "更新窗口|Reschedule", "time_fields", when=lambda r: r.state == "open")
    def retime(self, r, d):
        action.update(self, r, d)

    @command(
        "void", "撤销委托|Cancel order", [proof()], when=lambda r: r.state == "open", style="danger"
    )
    def void(self, r, d):
        action.update(self, r, d, True)

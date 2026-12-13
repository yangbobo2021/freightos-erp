# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..boards.base import (
    command,
    external,
    group,
    label,
    link,
    note,
    option,
    page,
    register,
    stamp,
    state,
    suggestions,
    table,
)
from ..boards.forms import Lookup, choice, code, count, flag, instant, proof, ref, text
from ..boards.freight import CATEGORIES, JOBS, PARTIES, qty
from ..boards.freight import amount_text as num
from ..road import cartage, places
from ..road import common as truck
from ..road.models import RoadOrder
from . import bookings as b
from . import calendar
from . import checkpoints as field
from . import common as c
from . import demand as a
from .models import YardVisit

ORDER = Lookup(
    RoadOrder,
    ("number", "reference", "customer__name"),
    lambda r: r.number + " · " + r.reference,
    {"state__in": ["planned", "released", "collected"]},
)
WHEN = [
    instant("earliest", "最早进闸|Earliest entry"),
    instant("latest", "最晚离场|Latest exit"),
    choice("policy", "安排偏好|Preference", a.POLICIES, default="early"),
]
FORM = [
    ref("yard", "场站|Yard", c.YARD),
    ref("customer", "委托方|Customer", PARTIES),
    text("reference", "客户预约号|Customer booking", 100),
    choice("service", "来场目的|Service", c.SERVICES),
    ref("carrier", "外部承运人|External carrier", PARTIES, False),
    ref("order", "关联已派车取送委托|Dispatched transport order", ORDER, False),
    ref("shipment", "关联单票|Shipment", JOBS, False),
    code(
        "driver",
        "司机作业编号|Driver reference",
        60,
        hint="使用约定的作业代码。关联派车时填写司机档案代码。|Agreed operational ID. For a dispatch use the driver code.",
    ),
    code("plate", "动力车牌|Power unit plate", 60),
    code("trailer", "挂车或底盘车牌|Trailer or chassis plate", 60, False),
    choice("vehicle", "动力车型|Vehicle", truck.POWER),
    qty("height", "车辆外高 m|Vehicle height m"),
    qty("gross", "车辆最大实载总重 kg|Peak vehicle gross kg"),
    qty("cargo", "装载重量含箱 kg|Load including container kg", 0, default="0"),
    choice("category", "货类|Category", CATEGORIES, default="general"),
    choice("equipment", "集装箱型|Equipment", c.SIZES, required=False),
    code("box", "箱号|Container", 11, False),
    flag("powered", "服务位需供电|Power needed at handling position"),
    choice("weighing", "附加过磅|Additional weighing", a.MEASURES, default="none"),
    count("duration", "主要作业 min|Handling min", 1, 10080),
    *WHEN,
]
CONFIRM = [text("snapshot", "预约版本|Version", 64, readonly=True), proof()]
RECEIPT = [
    instant("at", "实际时间|Actual time"),
    code("reference", "现场或客户凭证|Receipt reference", 100),
    proof(),
]


def plan(board, r, d):
    options, msg = calendar.solve(board, r, d)
    result = []

    def at(t):
        return places.at(r.yard.site, t)

    for x in options:
        primary = next(p for key, p, _, _ in x.steps if key == "service")
        intro = primary.code + " · " + at(x.steps[0][2])
        sample = str(x.estimate) if x.estimate else "—"
        result.append(
            option(
                [intro, intro],
                [
                    f"主要作业 {x.duration} 分钟 · 历史 {x.samples} 次 · 第 80 百分位 {sample} 分钟",
                    f"Handling {x.duration} min · {x.samples} past visits · P80 {sample} min",
                ],
                dict(calendar.fields(r, d), snapshot=x.key),
                [
                    table(
                        "预约衔接 · 场站时间|Linked slots · yard time",
                        ["步骤|Phase", "位置|Position", "开始|Start", "结束|Finish"],
                        [
                            [label(a.PHASES[key]), p.code, at(lo), at(hi)]
                            for key, p, lo, hi in x.steps
                        ],
                    )
                ],
            )
        )
    return suggestions(
        "change" if r.pk else "new",
        result,
        "按车辆、司机、场内转场和连续资源占用核对。历史缓冲仅在同场同类样本达到五次时启用。|Checks driver, vehicle and facility conflicts. Historical allowance needs five comparable visits.",
        [note(msg, "warning")] if msg else [],
    )


def compare(board, r, d):
    return plan(board, a.prepare(board.ws, d) if r is None else r, d)


def open_visit(r):
    return r.state in a.OPEN


def spans(r):
    rows = (
        r.plans.select_related("author__user")
        .prefetch_related("spans__point")
        .order_by("-revision")
    )
    return table(
        "预约历次占用|Reservations",
        [
            "版|Rev",
            "状态|Status",
            "步骤|Phase",
            "位置|Position",
            "开始|Start",
            "结束|End",
            "实际开始|Actual",
            "实际结束|Finished",
        ],
        [
            [
                v.revision,
                label(b.REVISIONS[v.state]),
                label(a.PHASES[x.phase]),
                c.point(x.point),
                stamp(x.start),
                stamp(x.end),
                stamp(x.began),
                stamp(x.completed),
            ]
            for v in rows
            for x in sorted(v.spans.all(), key=lambda x: x.sequence)
        ],
    )


def history(r):
    return table(
        "办理记录|History",
        [
            "凭证|Event",
            "操作|Action",
            "版|Rev",
            "发生|At",
            "参考|Reference",
            "经办|Operator",
            "依据|Evidence",
        ],
        [
            [
                e.number,
                label(b.EVENTS[e.kind]),
                e.revision,
                stamp(e.at),
                e.reference,
                e.actor.user.username,
                e.evidence,
            ]
            for e in r.events.select_related("actor__user").order_by("-pk")[:200]
        ],
    )


@register
class Visits(field.Checkpoints):
    slug = c.VISITS
    model = YardVisit
    title = "车辆预约与门岗|Gate appointments"
    noun = "进出预约|Appointment"
    subtitle = "比较闸口、地磅与作业位时段，核对来车和异常。|Coordinate entry, scales and handling, and reconcile arrivals."
    select = a.JOINS
    read = c.INSPECT
    write = c.PLAN
    states = a.STATES
    filters = {
        "yard": "yard_id",
        "customer": ("customer_id", "carrier_id"),
        "shipment": "shipment_id",
        "order": "order_id",
        "kind": "service",
    }
    search = ("number", "reference", "yard__code", "driver", "plate", "trailer", "box")
    order = ("-start", "-pk")
    columns = [
        "预约|Visit",
        "场站|Yard",
        "车牌|Vehicle",
        "目的|Reason",
        "进场|Entry",
        "离场|Exit",
        "箱号|Container",
        "状态|State",
    ]

    def overview(self, query):
        return page(field.queue(query))

    def row(self, r):
        return [
            c.visit(r),
            c.yard(r.yard),
            r.plate,
            label(c.SERVICES[r.service]),
            stamp(r.start),
            stamp(r.end),
            r.box,
            state(r.state, a.STATES),
        ]

    def display(self, r):
        gate = c.clerk(self.req)
        entries = list(b.schedule(r))
        v = r.plans.get(revision=r.revision)
        return page(
            *field.actual(r),
            field.readings(r),
            group(
                "来车与预约|Arrival details",
                [
                    ("场站|Yard", c.yard(r.yard)),
                    ("客户预约号|Reference", r.reference),
                    ("来场目的|Service", label(c.SERVICES[r.service])),
                    ("约定进场|Scheduled entry", stamp(r.start)),
                    ("约定离场|Scheduled exit", stamp(r.end)),
                    ("当地进场|Entry at site", places.at(r.yard.site, r.start)),
                    ("司机编号|Driver reference", r.driver),
                    ("动力车牌|Plate", r.plate),
                    ("挂车或底盘|Trailer", r.trailer),
                    ("车型|Vehicle", label(truck.POWER[r.vehicle])),
                    ("外高 m|Height m", num(r.height)),
                    ("预计总重 kg|Gross kg", num(r.gross)),
                    ("载重 kg|Load kg", num(r.cargo)),
                    ("货类|Goods", label(CATEGORIES[r.category])),
                    ("箱号|Container", r.box),
                    ("箱型|Equipment", r.equipment),
                    ("承运方|Carrier", r.carrier.name if r.carrier_id else ""),
                    ("附加过磅|Extra weighing", label(a.MEASURES[r.weighing])),
                ],
            ),
            group(
                "来源与安排|Request",
                [
                    ("客户|Customer", external(r.customer, "customers", "name")),
                    ("单票|Shipment", external(r.shipment, "shipments") if r.shipment_id else ""),
                    (
                        "取送委托|Transport order",
                        link(r.order, cartage.ORDERS)
                        if r.order_id and self.req.member.role in truck.MOVES
                        else (r.order.number if r.order_id else ""),
                    ),
                    ("最早进闸|Earliest entry", stamp(v.earliest)),
                    ("最晚离场|Latest exit", stamp(v.latest)),
                    ("原始时长 min|Requested min", r.duration),
                    ("预留 min|Planned min", v.duration),
                    ("历史次数|Sample", v.samples),
                    ("历史 P80 min|P80 min", v.estimate or "—"),
                    ("方案|Policy", label(a.POLICIES[v.policy])),
                    ("预约依据|Source", r.evidence),
                    ("当前办理依据|Latest evidence", v.evidence),
                ],
            )
            if not gate
            else None,
            spans(r),
            history(r) if not gate else None,
            notes=[note(r.reason, "warning")] if r.reason and not gate else [],
            extra=dict(
                state=r.state,
                revision=r.revision,
                arrived=r.arrived,
                entered=r.entered,
                departed=r.departed,
                measured=r.measured,
                start=r.start,
                end=r.end,
                spans=[
                    dict(seq=x.sequence, phase=x.phase, code=x.point.code, start=x.start, end=x.end)
                    for x in entries
                ],
            ),
        )

    @command("slots", "比较预约时段|Compare slots", FORM, create=True, style="ai", preview=True)
    def slots(self, r, d):
        return compare(self, r, d)

    @command("new", "确认预约|Book visit", [*FORM, *CONFIRM], create=True)
    def new(self, r, d):
        return b.reserve(self, a.prepare(self.ws, d), d)

    @command(
        "reschedule", "比较改约|Compare new times", WHEN, when=open_visit, preview=True, style="ai"
    )
    def reschedule(self, r, d):
        return compare(self, r, d)

    @command("change", "确认改约|Change appointment", [*WHEN, *CONFIRM], when=open_visit)
    def change(self, r, d):
        return b.reserve(self, r, d)

    @command("cancel", "取消预约|Cancel appointment", RECEIPT, when=open_visit)
    def cancel(self, r, d):
        b.stop(self, r, d)

    @command("miss", "登记未到|Record no show", RECEIPT, when=open_visit)
    def miss(self, r, d):
        b.stop(self, r, d, True)

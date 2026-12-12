# SPDX-FileCopyrightText: 2026 yangbobo2021

from ..access import COMMERCIAL, LEADS, SALES, record_event, revise
from ..boards.base import (
    Board,
    command,
    external,
    group,
    label,
    link,
    note,
    option,
    page,
    register,
    state,
    suggestions,
    table,
)
from ..boards.forms import choice, count, day, lines, location, number, proof, ref, text
from ..boards.freight import (
    CATEGORIES,
    DIRECTIONS,
    EQUIPMENT,
    MODES,
    PARTIES,
    ensure,
    lane,
    qty,
)
from ..boards.freight import amount_text as fmt
from ..movement import LANE_FIELDS, UNITS, Basis, Direction, Mode
from .calendar import Route, mask, route_query
from .models import Allotment, Quota, ServiceSegment
from .offices import CALENDAR, WEEK_HINT
from .space import Balance

MEASURES = {
    Basis.UNIT: "运输单元|Units",
    Basis.KG: "毛重 kg|Gross kg",
    Basis.CBM: "体积 m³|Volume m³",
    Basis.CHARGEABLE: "计费重量 kg|Chargeable kg",
    Basis.WM: "计费吨 W/M|Revenue tons",
}
BASES = {**MEASURES, Basis.JOB: "按票|Job"}
ACTIVE = {"active": "在用|Active", "closed": "已停用|Retired"}
DRAW_STATES = {"held": "已预留|Held", "used": "已使用|Used", "released": "已退还|Released"}
TIMES = [
    day("ready", "最早备货日|Earliest ready"),
    day("deadline", "最迟交付日|Delivery deadline", False),
]
COUNTING = [
    count("divisor", "体积折算除数|Volumetric divisor", 1, 1000000, default=6000),
    number("increment", "进位单位|Rounding step", hi="9999.999", default="1"),
]


def open_pool(r):
    return r.state == "active"


def integer_units(pool, *amounts):
    if pool.measure == Basis.UNIT:
        ensure(all(x == int(x) for x in amounts), "按运输单元计量需提供整数。")


def route_table(plan):
    return table(
        "班次与最迟时限|Service and latest dates",
        [
            "班次|Service",
            "线路|Lane",
            "日历|Calendar",
            "接货|Start",
            "出发|Departure",
            "到达|Arrival",
            "最晚接货|Latest handoff",
            "最晚出发|Latest departure",
        ],
        [
            [
                s["service"],
                s["origin"] + " → " + s["destination"],
                s["calendar"],
                s["start"],
                s["depart"],
                s["arrive"],
                plan["reverse"][i]["ready"] if plan["reverse"] else "",
                plan["reverse"][i]["depart"] if plan["reverse"] else "",
            ]
            for i, s in enumerate(plan["schedule"])
        ],
    )


def plan_option(pool, plan):
    deliver, ready = plan["arrival"], plan["latest"] or "—"
    return option(
        [f"可送达 {deliver}", f"Delivery {deliver}"],
        [f"最迟备货 {ready} · {pool.carrier}", f"Latest ready {ready} · {pool.carrier}"],
        plan,
        [route_table(plan)],
        str(plan["days"]) + " d",
    )


def commitment(q):
    return external(q.customer, "customers", "name") if q.customer_id else label("共享|Shared")


def allocations(rows):
    return table(
        "配额流水|Capacity ledger",
        [
            "记录|Draw",
            "单票|Shipment",
            "协议|Quota",
            "数量|Amount",
            "出发|Departure",
            "交付计划|Delivery",
            "状态|Status",
        ],
        [
            [
                link(d, "draws"),
                external(d.shipment, "shipments"),
                link(d.quota, "quotas"),
                fmt(d.quantity),
                d.departure,
                d.arrival,
                state(d.state, DRAW_STATES),
            ]
            for d in rows
        ],
    )


@register
class Allotments(Board):
    slug = "allotments"
    module = "trade"
    title = "承运合同|Carrier allotments"
    noun = "承运合同|Carrier allotment"
    subtitle = "分期供应量、客户保留量和工作日倒排|Capacity windows, protections and service dates"
    model = Allotment
    states = ACTIVE
    read = COMMERCIAL
    write = SALES
    select = ("delivery",)
    prefetch = ("quotas",)
    order = ("-start", "-pk")
    search = (
        "number",
        "reference",
        "origin",
        "destination",
        "carrier",
        "equipment",
        "segments__service",
    )
    filters = {k: k for k in (*LANE_FIELDS, "carrier", "equipment")}
    columns = (
        "合同|Allotment",
        "承运人|Carrier",
        "线路|Lane",
        "单元|Unit",
        "有效首程出发日|Departure window",
        "承诺|Capacity",
        "剩余|Free",
        "状态|Status",
    )

    def row(self, r):
        result = Balance(r)
        return [
            link(r, self.slug, hint=r.reference),
            r.carrier,
            lane(r),
            r.equipment,
            f"{r.start} → {r.end}",
            fmt(r.total),
            fmt(result.free),
            state(r.state, ACTIVE),
        ]

    def display(self, r):
        ledger = Balance(r)
        quotas = r.quotas.select_related("customer").order_by("id")
        return page(
            group(
                "承运约定|Allotment terms",
                [
                    ("签约参考|Reference", r.reference),
                    ("承运人|Carrier", r.carrier),
                    ("线路|Lane", lane(r)),
                    ("方式|Mode", label(MODES[r.mode])),
                    ("方向|Direction", label(DIRECTIONS[r.direction])),
                    ("单元|Equipment", r.equipment),
                    ("出发窗口|Service window", f"{r.start} → {r.end}"),
                    ("计量|Measure", label(MEASURES[r.measure])),
                    ("进位|Increment", fmt(r.increment)),
                    ("体积除数|Divisor", r.divisor),
                    ("末端日历|Final calendar", link(r.delivery, "calendars", "code")),
                    ("末端工作日|Delivery days", r.delivery_days),
                    ("合同证据|Authority", r.evidence),
                ],
            ),
            table(
                "运行段|Route segments",
                [
                    "班次|Service",
                    "方式|Mode",
                    "线路|Lane",
                    "本地日历|Local calendar",
                    "交接工作日|Handling",
                    "出发星期|Departures",
                    "运行天数|Transit",
                ],
                [
                    [
                        s.service,
                        label(MODES[s.mode]),
                        lane(s),
                        link(s.calendar, "calendars", "code"),
                        s.preparation,
                        s.weekdays,
                        s.transit,
                    ]
                    for s in r.segments.select_related("calendar")
                ],
            ),
            table(
                "协议配额|Customer allocations",
                [
                    "协议|Quota",
                    "客户|Customer",
                    "货类|Cargo",
                    "保留量|Protected",
                    "上限|Ceiling",
                    "已占|Used",
                    "可用|Available",
                    "状态|Status",
                ],
                [
                    [
                        link(q, "quotas"),
                        commitment(q),
                        label(CATEGORIES[q.category]),
                        fmt(q.reserved),
                        fmt(q.ceiling),
                        fmt(ledger.used.get(q.pk, 0)),
                        fmt(ledger.available(q)),
                        state(q.state, ACTIVE),
                    ]
                    for q in quotas
                ],
            ),
            allocations(r_draws(r)),
            notes=[
                note(
                    "首程计划出发日须在合同期内。余量含保留量。具体承运时刻以订舱回执为准。|First departure must fall inside the window. Free includes protected space. Confirm actual times with the carrier."
                )
            ],
            metrics=[
                ("承诺量|Total", fmt(r.total)),
                ("占用|Drawn", fmt(ledger.taken)),
                ("尚未使用|Remaining", fmt(ledger.free)),
                ("其中受保护|Of which protected", fmt(ledger.protected)),
            ],
            extra={
                "remaining": fmt(ledger.free),
                "protected": fmt(ledger.protected),
                "used": fmt(ledger.taken),
            },
        )

    @command(
        "new",
        "新建承运合同|New allotment",
        [
            text("reference", "合同或分期号|Agreement reference"),
            text("carrier", "承运人|Carrier", 100),
            choice("mode", "主运输方式|Main mode", MODES, default="ocean"),
            choice("direction", "业务方向|Direction", DIRECTIONS, default="export"),
            location("origin", "起运地|Origin"),
            choice("equipment", "装载单元|Equipment", EQUIPMENT, default="40HQ"),
            day("start", "首程出发自|From"),
            day("end", "首程出发至|Through"),
            choice("measure", "配额计量|Capacity measure", MEASURES, default="unit"),
            qty("total", "期间总量|Total"),
            *COUNTING,
            lines(
                "segments",
                "依次填写首程和中转段|Legs in order",
                [
                    choice(
                        "mode",
                        "方式|Mode",
                        {k: v for k, v in MODES.items() if k != Mode.MULTIMODAL},
                        default="ocean",
                    ),
                    text("service", "服务或班次|Service", 100),
                    location("destination", "本段到达地|End of leg"),
                    ref("calendar", "发站日历|Departure calendar", CALENDAR),
                    count("preparation", "交接工作日|Handling days", 0, 60, default=0),
                    text("weekdays", "出发星期|Departures", 7, default="1234567", hint=WEEK_HINT),
                    count("transit", "自然日运输时长|Transit days", 0, 365),
                ],
                hi=10,
            ),
            ref("delivery", "终到作业日历|Delivery calendar", CALENDAR),
            count("delivery_days", "末端工作日|Delivery days", 0, 60, default=0),
            proof("签约依据|Carrier evidence"),
        ],
        create=True,
        style="primary",
    )
    def create(self, r, d):
        legs = d.pop("segments")
        ensure(d["start"] <= d["end"], "请核对合同期间。")
        ensure(d["equipment"] in UNITS[d["mode"]], "装载单元与运输方式不符。")
        ensure(
            d["mode"] == Mode.MULTIMODAL or any(s["mode"] == d["mode"] for s in legs),
            "缺少主运输段。",
        )
        ensure(sum(x["transit"] for x in legs) <= 365, "请核对全程运输天数。")
        start = d["origin"]
        stations = {start}
        for part in legs:
            end = part["destination"]
            ensure(end not in stations, "请检查重复站点。")
            stations.add(end)
            part["origin"] = start
            ensure(part["calendar"].country == start[:2], "发站地点与日历国家或地区不符。")
            if d["direction"] == Direction.DOMESTIC:
                ensure(start[:2] == end[:2], "境内合同不能跨国家或地区。")
            part["weekdays"] = mask(part["weekdays"])
            ensure(
                set(part["weekdays"]) & set(part["calendar"].weekdays),
                "出发星期与日历工作日没有交集。",
            )
            start = end
        ensure(d["delivery"].country == start[:2], "终到日历与目的地国家或地区不符。")
        pool = self.add(Allotment, "CT", destination=start, **d)
        integer_units(pool, pool.total)
        for i, part in enumerate(legs, 1):
            self.add(ServiceSegment, pool=pool, seq=i, **part)
        return pool

    @command(
        "preview",
        "推算班次与备货|Calculate lead times",
        TIMES,
        when=open_pool,
        preview=True,
        style="ai",
    )
    def plan(self, r, d):
        pool = route_query(Allotment.objects.filter(pk=r.pk)).get()
        plan = Route(pool).plan(d["ready"], d["deadline"])
        tips = []
        if not plan["within"]:
            tips.append(
                note("首程已超出本合同期间。|First departure outside allotment.", "warning")
            )
        if not plan["on_time"]:
            tips.append(
                note("当前备货日无法满足交期。|Current ready date cannot meet deadline.", "warning")
            )
        return suggestions(
            "",
            [plan_option(r, plan)],
            "各站按当地作业日计算。交接按工作日，干线按自然日。|Local service dates. Handling uses working days. Transit uses calendar days.",
            tips,
        )

    @command(
        "allocate",
        "分配客户配额|Create quota",
        [
            ref("customer", "指定客户，留空为共享|Customer or blank for shared", PARTIES, False),
            choice("category", "货类|Cargo", CATEGORIES, default="general"),
            qty("reserved", "保留量|Protected quantity", 0, default="0"),
            qty("ceiling", "最高使用量|Maximum draw"),
            proof("协议及分配依据|Terms"),
        ],
        when=open_pool,
        style="primary",
    )
    def allocate(self, r, d):
        ledger = Balance(r)
        ensure(d["customer"] or not d["reserved"], "保留量须指定客户。")
        ensure(d["reserved"] <= d["ceiling"] <= r.total, "上限应介于保留量和合同量之间。")
        ensure(d["reserved"] <= ledger.free - ledger.protected, "剩余未保留配额不足。")
        integer_units(r, d["reserved"], d["ceiling"])
        return "quotas", self.add(Quota, "QA", pool=r, terms=d.pop("evidence"), **d)

    @command(
        "resize",
        "调整总量|Change total",
        [qty("total", "调整后总量|Revised total"), proof("变更依据|Amendment")],
        roles=LEADS,
        when=open_pool,
    )
    def resize(self, r, d):
        integer_units(r, d["total"])
        ledger = Balance(r)
        ensure(d["total"] >= ledger.taken + ledger.protected, "新总量无法覆盖已有占用与客户余量。")
        ensure(
            not r.quotas.filter(state="active", ceiling__gt=d["total"]).exists(),
            "请先调整客户使用上限。",
        )
        record_event(
            self.req, r, "quantity", previous=r.total, total=d["total"], authority=d["evidence"]
        )
        revise(r, total=d["total"])

    @command(
        "close",
        "结束承运合同|Retire contract",
        [proof()],
        when=open_pool,
        roles=LEADS,
        style="danger",
    )
    def close(self, r, d):
        ensure(not r.quotas.filter(state="active").exists(), "请先结束本合同的客户协议。")
        revise(r, state="closed")


def r_draws(r):
    from .models import Draw

    return (
        Draw.objects.filter(quota__pool=r).select_related("quota", "shipment").order_by("-id")[:120]
    )

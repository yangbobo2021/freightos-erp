# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import LEADS
from ..boards.base import (
    command,
    external,
    group,
    label,
    note,
    page,
    register,
    stamp,
    state,
    table,
)
from ..boards.forms import Lookup, choice, code, count, flag, instant, lines, proof, ref
from ..boards.freight import CATEGORIES, PARTIES, qty
from ..boards.freight import amount_text as num
from ..planning import SNAPSHOT
from ..railnet.boards import contacts
from . import common as c
from . import marshalling as m
from . import timetable as t
from .cards import REVIEWED, scope
from .incident_board import IncidentActions, references
from .models import RailAuthority, RailTrain, TrainWagon
from .operation_board import controls, receipt_table, work
from .path_board import cargo
from .reception_board import incoming

SEQUENCE = [
    count("position", "车序起点|Starting position", 1, 9999),
    count("first", "编入站序|Attach at stop", 1, 99, default=1),
    count("last", "摘下站序|Detach at stop", 2, 100, default=2),
    qty("reserve", "预留载重 kg|Reserve kg", 0, default="0"),
]
STOPS = lines(
    "calls",
    "运行图|Timetable",
    [
        ref("station", "货站|Station", c.STATION),
        instant("start", "到达或开始|Arrive or open"),
        instant("end", "发车或结束|Depart or close"),
        instant("cutoff", "截单时间|Freight cutoff", False),
        flag("drop", "允许卸货|Discharge"),
        qty("km", "下段里程 km|Next leg km", required=False),
        qty("gross", "下段含车总重 kg|Gross kg incl. wagons", required=False),
        qty("length", "下段总长度 m|Total length m", required=False),
        count("positions", "下段车数|Wagon count", 1, 9999, required=False),
    ],
    lo=2,
    hint="按站序填写，允许接货的车站须填写截单。末站仅填写站点和时间，并确认是否卸货。|One row per stop. Supply cutoff for pickup. Omit onward limits at the last stop.",
)
DRAFT = [
    ref("carrier", "铁路承运方|Carrier", PARTIES),
    code("service", "车次|Service", 80),
    code("reference", "开行凭证号|Service reference", 100),
    c.GAUGE,
    c.CARGO,
    STOPS,
    proof("承运通知或合同依据|Service authority"),
]
REQUESTS = [
    choice(
        "goal",
        "调配目标|Objective",
        {k: t.METHODS[k] for k in ("fit", "light", "compact")},
        default="fit",
    ),
    lines(
        "requests",
        "用车要求|Wagon requests",
        [
            *SEQUENCE,
            count("quantity", "连续车数|Consecutive wagons", 1, 200, default=1),
            choice("kind", "车种|Type", c.KINDS, default="van"),
            qty("volume", "最低容积 m³|Minimum m³", 0, default="0"),
            choice("category", "货类|Cargo", CATEGORIES, default="general"),
            code("pattern", "所需箱位组合|Required layout", 100, False),
            flag("shared", "需要合装|Sharing required"),
        ],
        hi=200,
        hint="每行按单节填最低需求和预留载重，例如从车序 5 起连续 10 节。|Per wagon. Choose row position and how many consecutive wagons to source.",
    ),
]
SLOT = Lookup(
    TrainWagon,
    ("wagon__serial", "wagon__number"),
    lambda x: f"{x.position} · {x.wagon.serial} · {x.first.seq} → {x.last.seq}",
    lambda q, req, r: t.bookings(q.filter(train=r, state="planned")),
)


def profile(r, stops):
    return group(
        "开行记录|Service",
        [
            ("车次|Service", r.service),
            ("承运方|Carrier", external(r.carrier, "customers", "name")),
            ("开行凭证|Reference", r.reference),
            ("轨距 mm|Gauge", r.gauge),
            ("始发|Origin", c.station(r.origin)),
            ("终到|Destination", c.station(r.destination)),
            ("全程 km|Distance km", num(sum(s.km for s in stops[:-1]))),
            ("最近实绩|Last report", stamp(r.last_at)),
        ],
    )


def timetable(stops):
    return table(
        "运行图 · 车站当地时间|Timetable · station local",
        [
            "站序|Stop",
            "货站|Station",
            "到达或开始|Arrival or open",
            "发车或结束|Departure or close",
            "接货截单|Pickup cutoff",
            "卸货|Drop",
            "里程 km|Distance km",
            "车数|Wagons",
            "总重 kg|Gross kg",
            "长度 m|Length m",
            "实到|Arrived",
            "实发|Departed",
        ],
        [
            [
                s.seq,
                c.station(s.station),
                c.here(s.station, s.start),
                c.here(s.station, s.end),
                c.here(s.station, s.cutoff),
                s.drop,
                num(s.km),
                s.positions,
                num(s.gross),
                num(s.length),
                c.here(s.station, s.inbound),
                c.here(s.station, s.outbound),
            ]
            for s in stops
        ],
    )


def segment_table(stops, capacity):
    return table(
        "区段使用及余量|Capacity by sector",
        [
            "区间|Segment",
            "用车|Assigned",
            "空重 kg|Tare kg",
            "计入载荷 kg|Capacity used kg",
            "余车数|Wagons left",
            "余重 kg|Remaining kg",
            "余长 m|Remaining m",
        ],
        [
            [
                stops[i - 1].station.code + " → " + stops[i].station.code,
                len(v["used"]),
                num(v["tare"]),
                num(v["cargo"]),
                v["positions"],
                num(v["gross"]),
                num(v["length"]),
            ]
            for i, v in capacity.items()
        ],
    )


def manifest(slots):
    return table(
        "车皮编排|Wagon plan",
        [
            "车序|Pos",
            "车号|Wagon",
            "车种|Type",
            "编入|From",
            "摘下|To",
            "预留 kg|Reserve kg",
            "标载 kg|Payload kg",
            "停用|Held",
            "方法|Method",
            "状态|Status",
            "调度|Planner",
            "依据|Evidence",
            "撤回|Withdrawal",
        ],
        [
            [
                x.position,
                c.wagon(x.wagon),
                label(c.KINDS[x.wagon.kind]),
                c.station(x.first.station),
                c.station(x.last.station),
                num(x.reserve),
                num(x.wagon.payload),
                x.wagon.held,
                label(t.METHODS[x.method]),
                state(x.state, t.SLOTS),
                x.actor.user.username,
                x.evidence,
                x.reason,
            ]
            for x in sorted(slots, key=lambda v: (v.state == "void", v.position, v.first.seq))
        ],
    )


def changes(train):
    return table(
        "班列变更|Schedule changes",
        [
            "登记|Logged",
            "凭证|Reference",
            "类型|Type",
            "自站序|From stop",
            "分钟|Minutes",
            "原始开车|Previous departure",
            "原始到达|Previous arrival",
            "车皮|Wagons",
            "经办|Actor",
            "依据|Evidence",
        ],
        [
            [
                stamp(x.created_at),
                x.reference,
                label("停开|Cancelled" if x.kind == "cancel" else "改点|Retimed"),
                x.first,
                x.minutes,
                stamp(x.original[0]["end"]),
                stamp(x.original[-1]["start"]),
                " · ".join(x.wagons),
                x.actor.user.username,
                x.evidence,
            ]
            for x in train.changes.select_related("actor__user").order_by("-pk")
        ],
    )


@register
class Trains(IncidentActions):
    slug = c.TRAINS
    model = RailTrain
    title = "班列与调车|Trains & wagons"
    noun = "班列|Train"
    subtitle = "查看各站到发和区段余量，核对可用车皮与后续衔接。|Check timetables, segment capacity and connections before assigning wagons."
    columns = [
        "车次|Service",
        "承运方|Carrier",
        "始发|From",
        "开车 · 当地|Depart · local",
        "终到|To",
        "到达 · 当地|Arrival · local",
        "轨距 mm|Gauge",
        "状态|Status",
    ]
    states = t.STATES
    search = (
        "service",
        "number",
        "reference",
        "carrier__name",
        "calls__station__code",
        "slots__wagon__serial",
    )
    filters = {
        "shipment": "hops__plan__order__shipment_id",
        "container": "hops__loads__lot__box_id",
        "consol": "hops__plan__order__shipment__consol_id",
        "customer": "carrier_id",
        "station": "calls__station_id",
        "wagon": "slots__wagon_id",
    }
    select = (*REVIEWED, "origin", "destination", "carrier")
    write = c.DISPATCH

    def row(self, r):
        return [
            c.train(r),
            r.carrier.name,
            c.station(r.origin),
            c.here(r.origin, r.departs),
            c.station(r.destination),
            c.here(r.destination, r.arrives),
            r.gauge,
            state(r.state, self.states),
        ]

    def display(self, r):
        stops = t.calls(r)
        slots = list(t.bookings(r.slots.all()).select_related("actor__user"))
        current = [x for x in slots if x.state != "void"]
        capacity = t.sectors(stops, current)
        held = any(x.wagon.held and x.state in t.LIVE for x in current)
        return page(
            *work(r, stops),
            profile(r, stops),
            timetable(stops),
            segment_table(stops, capacity),
            manifest(slots),
            cargo(r),
            incoming(r) if r.current else None,
            receipt_table(r.events.all()) if r.last_at else None,
            controls(RailAuthority.objects.filter(call__train=r)) if r.current else None,
            references(train=r),
            contacts(r) if self.req.member.role in (*c.OFFICE, c.Role.AUDITOR) else None,
            changes(r),
            scope(r),
            c.decisions(r),
            metrics=[
                ("车站|Stops", len(stops)),
                ("已排车|Assigned", len(current)),
                ("可用车数下限|Min remaining", min(v["positions"] for v in capacity.values())),
            ],
            notes=[note("有车皮停用，请核实排车。|A wagon is held. Recheck allocation.", "bad")]
            if held
            else [],
            extra=dict(
                state=r.state,
                current=r.current,
                slots=[
                    dict(
                        id=x.pk,
                        wagon=x.wagon_id,
                        position=x.position,
                        first=x.first.seq,
                        last=x.last.seq,
                        state=x.state,
                    )
                    for x in current
                ],
                available=[
                    dict(positions=v["positions"], gross=num(v["gross"]), length=num(v["length"]))
                    for v in capacity.values()
                ],
            ),
        )

    @command("new", "登记班列|Register train", DRAFT, create=True, style="primary")
    def new(self, r, d):
        return t.add_train(self, d)

    @command(
        "review",
        "核准开行|Verify service",
        c.DECISION,
        when=c.pending,
        roles=LEADS,
        style="primary",
    )
    def review(self, r, d):
        t.review(self, r, d)

    @command(
        "recommend", "推荐车皮|Suggest wagons", REQUESTS, when=t.available, style="ai", preview=True
    )
    def recommend(self, r, d):
        return m.plan(self, r, d)

    @command("accept", "确认排车|Confirm wagons", [SNAPSHOT, proof()], when=t.available)
    def accept(self, r, d):
        m.assign(self, r, d, True)

    @command(
        "assign",
        "指定车皮|Assign wagons",
        [
            lines(
                "rows",
                "排车明细|Assignments",
                [ref("wagon", "车皮|Wagon", c.WAGON), *SEQUENCE],
                hi=200,
            ),
            proof(),
        ],
        when=t.available,
    )
    def assign(self, r, d):
        m.assign(self, r, d)

    @command(
        "remove",
        "撤回排车|Remove wagons",
        [
            lines(
                "rows",
                "撤回明细|Withdrawals",
                [ref("slot", "车皮位置|Wagon position", SLOT)],
                hi=200,
            ),
            proof(),
        ],
        when=t.available,
        style="danger",
    )
    def remove(self, r, d):
        t.remove(self, r, c.picked(d["rows"], "slot"), d["evidence"])

    @command(
        "change",
        "班列改点|Retime service",
        [
            count("first", "从站序开始|From stop", 1, 100, default=1),
            count(
                "minutes",
                "调整分钟数|Shift in minutes",
                -43200,
                43200,
                hint="晚点填正数，提前填负数。|Positive for delay, negative for earlier.",
            ),
            c.REF,
            proof(),
        ],
        when=t.available,
    )
    def change(self, r, d):
        t.change(self, r, d)

    @command(
        "cancel",
        "停开班列|Cancel service",
        [c.REF, proof()],
        when=t.available,
        style="danger",
        roles=LEADS,
    )
    def cancel(self, r, d):
        t.change(self, r, d, True)

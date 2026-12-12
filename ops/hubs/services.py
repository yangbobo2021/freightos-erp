# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import LEADS, revise
from ..boards.base import command, external, group, label, link, page, register, stamp, state, table
from ..boards.forms import (
    Lookup,
    area,
    choice,
    code,
    count,
    instant,
    lines,
    location,
    number,
    proof,
    ref,
    text,
)
from ..boards.freight import PARTIES, ensure
from . import custody
from .common import (
    CONTROL,
    MEASURES,
    PASSAGES,
    RECEIVING,
    STATIONS,
    TRANSPORT,
    HubBoard,
    committed,
    residual,
)
from .models import HandOff, Passage, ServiceRun, Station


def endpoint(r):
    return link(r, "hub-stations", "code", r.place)


@register
class Stations(HubBoard):
    model = Station
    slug = "hub-stations"
    title = "枢纽与代理|Stations & agents"
    noun = "站点|Station"
    subtitle = "确定交接责任、站内换装时间和可处理的特殊货物。|Define custody, connection time and special handling."
    columns = [
        "站点|Station",
        "名称|Name",
        "地点|Location",
        "代理|Agent",
        "最短换装 · 分钟|Transfer min",
        "状态|State",
    ]
    states = {"open": "运营中|Open", "closed": "已停用|Closed"}
    search = ("number", "code", "name", "place", "agent__name")
    filters = {"customer": "agent_id"}
    select = ("agent",)

    def headline(self, s):
        return s.code

    def row(self, s):
        return [
            endpoint(s),
            s.name,
            s.place,
            external(s.agent, "customers", "name"),
            s.transfer,
            state(s.state, self.states),
        ]

    def display(self, s):
        return page(
            group(
                "作业安排|Handling",
                [
                    ("编号|Number", s.number),
                    ("站点|Station", s.name),
                    ("地点|Location", s.place),
                    ("运营代理|Agent", external(s.agent, "customers", "name")),
                    ("换装分钟|Connection minutes", s.transfer),
                    ("专项服务依据|Special handling evidence", s.authority),
                    ("停用依据|Closure", s.reason),
                ],
            ),
            table(
                "已核准专项|Enabled handling",
                ["货类|Category"],
                [[label(CONTROL[c])] for c in s.controlled],
            ),
            table(
                "近期出站|Next departures",
                ["班次|Run", "目的|To", "运输|Mode", "发车|Departure", "承运人|Carrier"],
                [
                    [
                        link(r, "hub-runs", "service", r.number),
                        endpoint(r.end),
                        label(TRANSPORT[r.mode]),
                        stamp(r.depart),
                        r.carrier,
                    ]
                    for r in s.outbound.filter(state="open")
                    .select_related("end")
                    .order_by("depart")[:30]
                ],
            ),
        )

    @command(
        "new",
        "登记站点|Add station",
        [
            code("code", "站点代码|Station code", 24),
            text("name", "站点名称|Station name"),
            location("place", "地点码|Location"),
            ref("agent", "负责代理|Responsible agent", PARTIES),
            count("transfer", "最短换装分钟|Minimum transfer minutes", 0, 43200, default=60),
            lines(
                "controlled",
                "专项服务|Special handling",
                [choice("category", "货类|Category", CONTROL)],
                lo=0,
                hi=len(CONTROL),
            ),
            area("authority", "专项服务核准依据|Handling approval", 300),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        d["controlled"] = sorted(set(x["category"] for x in d["controlled"]))
        ensure(not d["controlled"] or d["authority"], "请登记专项服务核准依据。")
        ensure(not self.query().filter(code=d["code"]).exists(), "站点代码已使用。")
        return self.add(Station, "HS", **d)

    @command(
        "close", "停用站点|Close station", [proof()], roles=LEADS, when=lambda r: r.state == "open"
    )
    def close(self, s, d):
        for items in (s.inbound, s.outbound):
            ensure(
                not items.filter(state__in=("open", "sent")).exists(), "请先处理本站未完成班次。"
            )
        revise(s, state="closed", reason=d["evidence"])


RECEIVE = Lookup(
    Passage,
    ("leg__shipment__number", "leg__shipment__hbl", "plan__number"),
    lambda p: p.plan.number + " · " + p.leg.shipment.number,
    lambda q, req, run: q.filter(run=run, state="sent").select_related("plan", "leg__shipment"),
)
CHECKS = Lookup(
    HandOff,
    ("mark", "passage__plan__number"),
    lambda c: c.mark + " · " + c.passage.plan.number,
    lambda q, req, run: q.filter(
        passage__run=run, passage__state="sent", void_reason=""
    ).select_related("passage__plan"),
)
BILL = ref("passage", "承运票|Booked bill", RECEIVE)


@register
class Runs(HubBoard):
    model = ServiceRun
    slug = "hub-runs"
    title = "班次与分拨|Runs & distribution"
    noun = "班次|Service"
    subtitle = "管理逐段共载能力，整批启运，分票签收。|Commit space, dispatch a manifest and receive by bill."
    columns = [
        "班次|Run",
        "班名|Service",
        "从|From",
        "到|To",
        "方式|Mode",
        "计划发出|Scheduled",
        "状态|State",
    ]
    states = {
        "open": "待发|Scheduled",
        "sent": "运输与收货|Receiving",
        "done": "交接完毕|Complete",
        "cancelled": "取消|Cancelled",
    }
    select = ("start__agent", "end__agent")
    filters = {
        "customer": ("start__agent_id", "end__agent_id", "passages__plan__shipment__customer_id"),
        "shipment": "passages__plan__shipment_id",
        "consol": "passages__plan__shipment__consol_id",
    }
    search = (
        "number",
        "service",
        "carrier",
        "start__place",
        "end__place",
        "start__code",
        "end__code",
        "passages__plan__shipment__number",
    )

    def row(self, r):
        return [
            link(r, self.slug),
            r.service,
            endpoint(r.start),
            endpoint(r.end),
            label(TRANSPORT[r.mode]),
            stamp(r.depart),
            state(r.state, self.states),
        ]

    def display(self, r):
        left = residual(r, committed([r.pk]))
        loads = list(
            r.passages.select_related("plan__shipment", "leg")
            .prefetch_related("receipts__actor__user")
            .order_by("id")
        )
        return page(
            group(
                "运输与责任代理|Carriage and agents",
                [
                    ("班名|Service", r.service),
                    ("承运人|Carrier", r.carrier),
                    ("起点|Origin", endpoint(r.start)),
                    ("发送代理|Origin agent", r.start.agent.name),
                    ("终点|Destination", endpoint(r.end)),
                    ("接收代理|Destination agent", r.end.agent.name),
                    ("计划启运|Departure", stamp(r.depart)),
                    ("计划到站|Arrival", stamp(r.arrive)),
                    ("实际启运|Sent", stamp(r.sent_at)),
                    ("全部到站|Last receipt", stamp(r.received_at)),
                    ("发运凭据|Dispatch", r.evidence),
                    ("撤销依据|Cancelled", r.reason),
                ],
            ),
            table(
                "运力余额|Capacity",
                ["统计|Measure", *MEASURES],
                [
                    [label("上限|Limit"), r.capacity, str(r.weight), str(r.volume)],
                    [label("余量|Unused"), *map(str, left)],
                ],
            ),
            table(
                "分拨清单|Manifest",
                [
                    "计划|Route",
                    "单票|Shipment",
                    "分段|Leg",
                    "原件数|Booked",
                    "实收 / 货损|In / damaged",
                    "核准件|Released",
                    "状态|State",
                    "说明|Evidence",
                ],
                [
                    [
                        link(p.plan, "hub-plans"),
                        external(p.plan.shipment, "shipments"),
                        p.leg.sequence,
                        p.plan.shipment.packages,
                        " / ".join(map(str, custody.tally(p)[:2])),
                        p.forwarded,
                        state(p.state, PASSAGES),
                        p.resolution or p.reason,
                    ]
                    for p in loads
                ],
            ),
            table(
                "到站记录|Inbound receipts",
                [
                    "单票|Shipment",
                    "标记|Mark",
                    "收货|Received",
                    "实收|Count",
                    "货损|Damage",
                    "经办|User",
                    "凭据|Evidence",
                    "异常|Note",
                    "撤回|Void",
                ],
                [
                    [
                        p.plan.shipment.number,
                        x.mark,
                        stamp(x.received_at),
                        x.packages,
                        x.damaged,
                        x.actor.user.first_name,
                        x.evidence,
                        x.note,
                        x.void_reason,
                    ]
                    for p in loads
                    for x in p.receipts.all()
                ],
            ),
            extra={
                "free": [str(x) for x in left],
                "items": [
                    {
                        "id": p.pk,
                        "job": p.plan.shipment_id,
                        "state": p.state,
                        "receipts": [x.pk for x in p.receipts.all()],
                    }
                    for p in loads
                ],
            },
        )

    @command(
        "new",
        "发布班次|Publish run",
        [
            ref("start", "起点站|Origin station", STATIONS),
            ref("end", "终点站|Destination station", STATIONS),
            choice("mode", "方式|Mode", TRANSPORT),
            text("carrier", "承运人|Carrier", 100),
            text("service", "班名|Service"),
            instant("depart", "计划启运|Planned departure"),
            instant("arrive", "计划到站|Planned arrival"),
            count("capacity", "可载件数|Piece limit"),
            number("weight", "载重 kg|Weight kg"),
            number("volume", "容积 m³|Volume m³"),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        ensure(d["start"] != d["end"] and d["arrive"] > d["depart"], "请核对始末站和时间。")
        ensure(d["start"].agent.active and d["end"].agent.active, "请先启用代理。")
        ensure(
            not self.query()
            .filter(**{k: d[k] for k in ("start", "end", "carrier", "service", "depart")})
            .exists(),
            "班次已发布。",
        )
        return self.add(ServiceRun, "HR", **d)

    @command(
        "dispatch",
        "整班启运|Dispatch",
        [instant("sent_at", "实际启运|Actual departure"), proof("交运凭证|Dispatch reference")],
        when=lambda r: r.state == "open",
        style="primary",
    )
    def send(self, r, d):
        custody.dispatch(self, r, d)

    @command(
        "cancel", "取消班次|Cancel run", [proof()], roles=LEADS, when=lambda r: r.state == "open"
    )
    def cancel(self, r, d):
        revise(r, state="cancelled", reason=d["evidence"])
        for p in r.passages.filter(state="reserved").select_related("plan__shipment"):
            custody.missed(self.req, p.plan, r, d["evidence"])

    @command(
        "receive",
        "到站签收|Record receipt",
        [
            BILL,
            code("mark", "批次或标记|Batch or mark", 60),
            count("packages", "本批件数|Pieces", 0),
            count("damaged", "其中受损|Damaged", 0, default=0),
            instant("received_at", "实际接收|Received at"),
            area("note", "货况|Condition", 300),
            proof("签收凭证|Receipt"),
        ],
        roles=RECEIVING,
        when=lambda r: r.state == "sent",
        style="primary",
    )
    def receive(self, r, d):
        custody.receipt(self, r, d)

    @command(
        "reverse",
        "撤回签收|Void receipt",
        [ref("receipt", "签收批次|Receipt", CHECKS), proof()],
        roles=RECEIVING,
        when=lambda r: r.state == "sent",
    )
    def reverse(self, r, d):
        revise(d["receipt"], void_reason=d["evidence"])
        revise(d["receipt"].passage)
        revise(d["receipt"].passage.plan)

    @command(
        "close",
        "分票结收|Reconcile bill",
        [BILL, proof("理货依据|Tally record")],
        roles=RECEIVING,
        when=lambda r: r.state == "sent",
    )
    def close(self, r, d):
        custody.close(self, r, d)

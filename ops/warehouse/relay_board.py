# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import LEADS
from ..boards.base import command, external, group, label, link, page, register, stamp, state, table
from ..boards.forms import Lookup, code, count, instant, lines, proof, ref, text
from ..boards.freight import amount_text as num
from ..boards.freight import qty
from ..entries.validation import attrs
from ..hubs.models import HandOff
from . import common as c
from . import relay as s
from .models import Relay, RelayPiece

AT = instant("at", "实际时间|Actual time")
SCAN = text("scan", "扫描包件标识|Package scan", 100, scanner=True)
DETAIL = [
    text("tag", "独立标识或 SSCC|Unit ID or SSCC", 80),
    count("packages", "件数|Pieces"),
    qty("weight", "毛重 kg|Gross kg"),
    qty("volume", "体积 m³|Volume m³", "0"),
]
HAND = Lookup(
    HandOff,
    ("mark", "passage__plan__shipment__number"),
    lambda x: f"{x.mark} · {x.packages}",
    lambda q, req, obj: q.filter(passage=obj.passage, void_reason=""),
)
COLS = [
    "物流标识|Package",
    "中转单|Transit",
    "单票|Shipment",
    "货位|Bin",
    "件数|Pieces",
    "毛重 kg|Gross kg",
    "体积 m³|Volume m³",
    "集货容器|Group",
    "状态|State",
]
EVENTS = {
    "receive": "入位|Received",
    "move": "移位或集货|Move / group",
    "split": "拆分|Split",
    "child": "拆分接收|Child",
    "load": "装载|Loaded",
    "unload": "撤载|Unloaded",
    "hold": "异常|Issue",
    "resolve": "解除|Resolved",
    "dispatch": "发运|Dispatched",
    "void": "撤销入账|Reversed",
}


def stored(b):
    return table(
        "中转货物|Transit packages",
        COLS,
        map(piece_row, b.relayed.filter(state__in=s.ACTIVE).select_related(*s.REL)[:100]),
    )


def piece_row(x):
    return [
        link(x, s.PIECES, "tag", x.number),
        link(x.relay, s.SLUG),
        external(x.relay.passage.plan.shipment, "shipments"),
        c.at_bin(x.bin),
        x.packages,
        num(x.weight),
        num(x.volume),
        x.group,
        state(x.state, Pieces.states),
    ]


def context(r):
    p = r.passage
    job = p.plan.shipment
    nxt = r.forward if r.forward_id else s.onward(p)
    return group(
        "运单与换装|Waybill and connection",
        [
            ("中转单|Transit", link(r, s.SLUG)),
            ("场站仓|Site", c.at_site(r.warehouse)),
            ("单票|Shipment", external(job, "shipments")),
            ("客户|Customer", external(job.customer, "customers", "name")),
            ("分单|House bill", job.hbl),
            ("联运|Routing", link(p.plan, "hub-plans")),
            ("到站班次|Inbound", link(p.run, "hub-runs")),
            ("到站核准|Received", stamp(p.released_at)),
            ("续运班次|Connection", link(nxt.run, "hub-runs") if nxt else ""),
            ("预计启运|Scheduled", stamp(nxt.run.depart) if nxt else ""),
            ("出仓时间|Sent", stamp(r.completed)),
            ("入账核对|Tally", r.tally),
        ],
    )


@register
class Relays(c.StockBoard):
    model = Relay
    slug = s.SLUG
    title = "中转仓运单|Transit warehouse"
    subtitle = (
        "由枢纽实收生成中转单，核对实装、库位及下程。|Transit waybills from verified hub arrivals."
    )
    noun = "中转单|Transit"
    states = {
        "expected": "待入账|Expected",
        "receiving": "核对中|Receiving",
        "working": "待装载|Handling",
        "loaded": "已装齐|Loaded",
        "sent": "已发出|Sent",
    }
    columns = [
        "中转单|Transit",
        "仓库|Site",
        "单票|Shipment",
        "分单|House bill",
        "到站班次|Run",
        "核准件数|Pieces",
        "交接时间|Updated",
        "状态|State",
    ]
    select = ("warehouse", "passage__plan__shipment__customer", "passage__run", "passage__leg")
    search = (
        "number",
        "warehouse__code",
        "passage__plan__shipment__hbl",
        "passage__plan__shipment__number",
        "passage__run__number",
        "pieces__tag",
        "pieces__group",
    )
    filters = {
        "warehouse": "warehouse_id",
        "customer": "passage__plan__shipment__customer_id",
        "shipment": "passage__plan__shipment_id",
        "consol": "passage__plan__shipment__consol_id",
        "arrival": "passage__run_id",
        "passage": "passage_id",
    }

    def row(self, r):
        j = r.passage.plan.shipment
        return [
            link(r, self.slug),
            c.at_site(r.warehouse),
            external(j, "shipments"),
            j.hbl,
            link(r.passage.run, "hub-runs"),
            r.passage.forwarded,
            stamp(r.last_at),
            state(r.state, self.states),
        ]

    def display(self, r):
        (count, weight, volume), marks = s.quantity(r)
        units = list(s.live(r).select_related(*s.REL).order_by("pk"))
        return page(
            context(r),
            table(
                "到站交接标记|Received marks",
                [
                    "标识|Mark",
                    "实收|Received",
                    "残损|Damaged",
                    "中转入位|In transit",
                    "交接凭证|Evidence",
                ],
                [
                    (x.mark, x.packages, x.damaged, marks[x.pk], x.evidence)
                    for x in r.passage.receipts.filter(void_reason="")
                ],
            ),
            table("中转包件|Logistic units", COLS, map(piece_row, units[:200])),
            metrics=[
                ("核准续运|Authorized", r.passage.forwarded),
                ("已入账|Logged", count),
                ("已装载|Loaded", sum(x.packages for x in units if x.state in ("loaded", "sent"))),
                ("毛重 kg|Gross kg", num(weight)),
            ],
            extra=dict(
                state=r.state,
                packages=count,
                weight=num(weight),
                volume=num(volume),
                pieces=[
                    attrs(x, ("pk", "state", "tag", "bin_id", "group", "outbound_id"))
                    for x in units[:200]
                ],
            ),
        )

    @command(
        "receive",
        "标识入位|Receive units",
        [
            AT,
            lines(
                "items",
                "包件|Transit packages",
                [
                    ref("mark", "到站批次|Inbound mark", HAND),
                    ref(
                        "bin",
                        "中转位|Transit bin",
                        c.bins("relay", warehouse=lambda r: r.warehouse),
                    ),
                    *DETAIL,
                ],
            ),
            proof(),
        ],
        when=lambda r: r.state in ("expected", "receiving"),
        style="primary",
    )
    def receive(self, r, d):
        s.receive(self, r, d)

    @command(
        "tally",
        "核对入账|Verify tally",
        [proof()],
        when=lambda r: r.state == "receiving",
        style="primary",
    )
    def tally(self, r, d):
        s.tally(self, r, d)


def movable(r):
    return r.state in ("stored", "staged") and r.relay.state == "working"


@register
class Pieces(c.StockBoard):
    model = RelayPiece
    slug = s.PIECES
    title = "中转包件与装载|Transfer units & loading"
    subtitle = (
        "按标签拆分、移位、集货并逐次核对实际装载。|Split, move, consolidate and load by label."
    )
    noun = "包件|Package"
    states = {
        "stored": "中转中|Stored",
        "staged": "待装|Staged",
        "hold": "冻结|Held",
        "loaded": "已装|Loaded",
        "sent": "已发|Dispatched",
        "split": "已拆分|Split",
        "void": "已撤销|Voided",
    }
    select = s.REL
    columns = COLS
    filters = {
        "warehouse": "relay__warehouse_id",
        "customer": "relay__passage__plan__shipment__customer_id",
        "shipment": "relay__passage__plan__shipment_id",
        "consol": "relay__passage__plan__shipment__consol_id",
        "run": "outbound__run_id",
        "relay": "relay_id",
        "bin": "bin_id",
    }
    search = (
        "number",
        "tag",
        "group",
        "mark__mark",
        "relay__number",
        "relay__passage__plan__shipment__number",
        "relay__passage__plan__shipment__hbl",
        "outbound__run__number",
    )

    def row(self, r):
        return piece_row(r)

    def headline(self, r):
        return r.tag + " · " + r.number

    def display(self, r):
        return page(
            context(r.relay),
            group(
                "包装身份|Identity",
                [
                    ("到站标记|Inbound mark", r.mark.mark),
                    ("原包件|Parent", link(r.origin, self.slug, "tag") if r.origin_id else ""),
                    ("货位|Position", c.at_bin(r.bin)),
                    ("集货码|Container", r.group),
                    (
                        "当前装载|Loaded to",
                        link(r.outbound.run, "hub-runs") if r.outbound_id else "",
                    ),
                    ("异常|Exception", r.condition),
                ],
            ),
            table("拆分去向|Split units", COLS, map(piece_row, r.children.select_related(*s.REL)))
            if r.state == "split"
            else None,
            table(
                "场内轨迹|Handling history",
                [
                    "时间|Time",
                    "作业|Activity",
                    "位置|Position",
                    "容器|Container",
                    "班次|Run",
                    "经办|Operator",
                    "依据|Evidence",
                ],
                [
                    (
                        stamp(x.at),
                        label(EVENTS[x.kind]),
                        c.at_bin(x.bin),
                        x.group,
                        link(x.outbound.run, "hub-runs") if x.outbound_id else "",
                        x.actor.user.username,
                        x.evidence,
                    )
                    for x in r.events.select_related(
                        "bin__warehouse", "outbound__run", "actor__user"
                    )
                ],
            ),
            metrics=[
                ("件数|Pieces", r.packages),
                ("毛重 kg|Gross kg", num(r.weight)),
                ("体积 m³|Volume m³", num(r.volume)),
            ],
            extra=attrs(r, ("state", "tag", "group", "outbound_id", "packages")),
        )

    @command(
        "move",
        "移位或集货|Move or group",
        [
            AT,
            SCAN,
            text("source", "原货位码|Source code", 60, scanner=True),
            ref(
                "bin",
                "目标货位|Destination",
                c.bins("relay", "relay_stage", warehouse=lambda x: x.relay.warehouse),
            ),
            text("target", "目标实扫码|Target scan", 60, scanner=True),
            text("group", "集货码（留空拆组）|Group (blank to ungroup)", 80, False),
            proof(),
        ],
        when=movable,
        style="primary",
    )
    def move(self, r, d):
        s.move(self, r, d)

    @command(
        "split",
        "拆分标签|Split units",
        [AT, SCAN, lines("items", "新标识|Child units", DETAIL, lo=2), proof()],
        when=movable,
    )
    def split(self, r, d):
        s.split(self, r, d)

    @command(
        "load",
        "核对装载|Load",
        [
            AT,
            SCAN,
            text("container", "集货扫码|Group scan", 100, False),
            code("run", "班次单号|Service run number", 22),
            proof(),
        ],
        when=lambda r: r.state == "staged",
        style="primary",
    )
    def load(self, r, d):
        s.load(self, r, d)

    @command("unload", "撤载|Undo load", [AT, SCAN, proof()], when=lambda r: r.state == "loaded")
    def unload(self, r, d):
        s.unload(self, r, d)

    @command("hold", "暂停交接|Hold", [AT, proof()], when=movable, style="danger")
    def hold(self, r, d):
        s.hold(self, r, d)

    @command(
        "resolve", "核准恢复|Resolve", [AT, proof()], roles=LEADS, when=lambda r: r.state == "hold"
    )
    def resolve(self, r, d):
        s.release(self, r, d)

    @command(
        "void",
        "撤销错误入账|Reverse entry",
        [AT, SCAN, proof()],
        when=lambda r: r.relay.state == "receiving" and r.state == "stored" and not r.origin_id,
    )
    def void(self, r, d):
        s.scan_plate(d["scan"], r.tag)
        s.trace(self, r, d["at"], "void", d["evidence"], state="void")
        s.touch(r.relay, d["at"])

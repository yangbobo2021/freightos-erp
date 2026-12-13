# SPDX-FileCopyrightText: 2026 yangbobo2021
import json
from dataclasses import replace

from ..access import record_event, revise
from ..boards.base import command, external, group, label, link, page, register, stamp, state, table
from ..boards.forms import Lookup, area, choice, code, count, flag, instant, lines, proof, ref, text
from ..boards.freight import CATEGORIES, DIRECTIONS, JOBS, PARTIES, qty
from ..boards.freight import amount_text as num
from ..models import CargoLine, Container, Customer
from . import common as c
from . import orders as o
from .incident_board import references
from .models import RailLot, RailOrder, RailStation
from .note_board import register_notes
from .operation_board import order_movement
from .path_board import reservations
from .reception_board import ReceiptActions, distribution
from .stay_board import stay_register

BOX = Lookup(
    Container,
    ("code", "seal", "shipment__number"),
    lambda x: x.code + " · " + x.seal,
    lambda q, req, r: q.filter(shipment_id=r.shipment_id, returned=False) if r else q.none(),
)
SOURCE = Lookup(
    CargoLine,
    ("goods", "sku", "hs_code"),
    lambda x: f"{x.goods} · {x.sku} · {x.packages} · {num(x.weight)} kg",
    lambda q, req, r: q.filter(shipment_id=r.shipment_id, void_reason="") if r else q.none(),
)
LOT = Lookup(
    RailLot,
    ("mark", "box__code"),
    lambda x: x.mark + " · " + num(x.weight) + " kg",
    lambda q, req, r: q.filter(order=r, reason=""),
)
TERMS = [
    instant("ready", "到站就绪|Ready at station"),
    instant("deadline", "到达时限|Arrive by"),
    count("transfers", "最多换车次数|Maximum connections", 0, 5, default=0),
    flag("reload", "允许换装|Allow transloading"),
    flag("restricted", "限本运营企业承运|Contract operator only"),
    lines(
        "corridor",
        "指定经由站|Required stops",
        [ref("station", "经由站|Via", c.STATION)],
        lo=0,
        hi=20,
    ),
    lines(
        "excluded",
        "不使用的承运方|Excluded carriers",
        [ref("carrier", "承运方|Carrier", PARTIES)],
        lo=0,
        hi=100,
    ),
    area("instructions", "运输条件及特殊要求|Carriage conditions", 500),
]
OPEN = [
    ref("shipment", "单票|Shipment", JOBS),
    count(
        "sequence",
        "铁路段序号|Rail leg number",
        0,
        100,
        default=0,
        hint="全程铁路且没有分段时填 0。|Use 0 for a rail job without separate legs.",
    ),
    code("reference", "委托编号|Order reference", 100),
    ref("operator", "受托运营企业|Contract operator", PARTIES),
    choice("service", "运输服务|Service", o.SERVICES, default="full"),
    ref("origin", "发站|From", c.STATION),
    ref("destination", "到站|To", c.STATION),
    code(
        "pool",
        "同装许可组|Sharing pool",
        60,
        False,
        hint="仅在允许合装的零担或箱运委托填写。留空独占。|Enter an approved pool for compatible part loads or boxes. Blank means exclusive.",
    ),
    *TERMS,
    proof(),
]
LOT_HEADER = [
    code("mark", "货批标记|Lot mark", 70),
    choice("kind", "车种要求|Wagon type", c.KINDS, default="van"),
]
CONTENTS = [
    *LOT_HEADER,
    ref("box", "在用货柜|Container", BOX, False),
    qty("tare", "空箱及辅材重 kg|Box and materials kg", 0, default="0"),
    lines(
        "items",
        "本批货物|Contents",
        [
            ref("cargo", "来源货项|Source line", SOURCE, False),
            text("packing", "包装种类|Packaging", 80),
            count("packages", "件数|Packages"),
            qty("weight", "含包装毛重 kg|Gross kg"),
            qty("volume", "体积 m³|Volume m³", 0, default="0"),
        ],
        hi=200,
        hint="按可分配的数量填写，有明细时请逐项引用。|Cite individual cargo lines when present. Quantities are net of prior allocations.",
    ),
    proof(),
]


def order_details(r):
    job = r.shipment
    via = RailStation.objects.filter(workspace=r.workspace).in_bulk(r.corridor)
    return group(
        "委托与时限|Booking terms",
        [
            ("委托号|Order", r.reference),
            ("单票|Shipment", external(job, "shipments")),
            ("铁路段序号|Rail leg", r.leg.sequence if r.leg_id else ""),
            ("委托客户|Customer", external(job.customer, "customers", "name")),
            ("方向|Direction", label(DIRECTIONS[job.direction])),
            ("受托运营企业|Operator", external(r.operator, "customers", "name")),
            ("服务|Service", label(o.SERVICES[r.service])),
            ("发站|Origin", c.station(r.origin)),
            ("就绪 · 当地|Ready · local", c.here(r.origin, r.ready)),
            ("到站|Destination", c.station(r.destination)),
            ("时限 · 当地|Due · local", c.here(r.destination, r.deadline)),
            ("经由|Required stops", " → ".join(c.station_name(via[k]) for k in r.corridor)),
            ("最多换车|Max connections", r.transfers),
            ("允许换装|Transloading", r.reload),
            ("同装许可组|Sharing pool", r.pool),
            ("限指定企业|Operator only", r.restricted),
            (
                "排除承运方|Excluded",
                " · ".join(
                    Customer.objects.filter(workspace=r.workspace, pk__in=r.excluded).values_list(
                        "name", flat=True
                    )
                ),
            ),
            ("特殊要求|Conditions", r.instructions),
            ("受理号|Booking", r.booking),
            ("受理时间|Confirmed", stamp(r.confirmed_at)),
            ("登记人|Created by", r.author.user.username),
            ("委托凭证|Evidence", r.evidence),
            ("取消依据|Cancellation", r.reason),
        ],
    )


def content_table(r):
    return table(
        "批次与货项|Lots and contents",
        [
            "标记|Mark",
            "车种|Type",
            "箱号|Container",
            "封志|Seal",
            "箱重 kg|Tare kg",
            "品名|Goods",
            "货类|Category",
            "包装|Packing",
            "件数|Packages",
            "毛重 kg|Weight kg",
            "体积 m³|Volume m³",
            "依据|Evidence",
            "撤回|Removed",
        ],
        [
            [
                x.mark,
                label(c.KINDS[x.kind]),
                external(x.box, "containers", "code") if x.box_id else "",
                x.seal,
                num(x.tare),
                p.goods,
                label(CATEGORIES[p.category]),
                p.packing,
                p.packages,
                num(p.weight),
                num(p.volume),
                x.evidence,
                x.reason,
            ]
            for x in r.lots.select_related("box").prefetch_related("parts").order_by("pk")
            for p in x.parts.all()
        ],
    )


def ledger(r):
    return table(
        "同票同段余量|Unallocated on this segment",
        [
            "货物|Goods",
            "货号|SKU",
            "总件数|Total pieces",
            "余件|Remaining",
            "余重 kg|Remaining kg",
            "余量 m³|Remaining m³",
        ],
        [
            [source.goods, getattr(source, "sku", ""), source.packages, pieces, num(kg), num(cube)]
            for source, (pieces, kg, cube) in o.remaining(r).values()
        ],
    )


def messages(r):
    return table(
        "委托往来|Carrier correspondence",
        [
            "版次|Revision",
            "时间|Time",
            "动作|Action",
            "凭证|Reference",
            "责任方|Counterparty",
            "发出清单|Submitted marks",
            "经办|Actor",
            "依据|Evidence",
        ],
        [
            [
                x.revision,
                stamp(x.at),
                label(o.ACTIONS[x.action]),
                x.reference,
                x.counterparty,
                " · ".join(row["mark"] for row in x.content.get("lots", [])),
                x.actor.user.username,
                x.evidence,
            ]
            for x in r.messages.select_related("actor__user").order_by("-pk")
        ],
    )


@register
class Orders(ReceiptActions):
    model = RailOrder
    slug = c.BOOKINGS
    title = "铁路委托|Rail bookings"
    noun = "委托|Booking"
    subtitle = "按运输段拆分货批，核对车种、箱封和承运回复。|Split cargo by segment and confirm wagon, seal and booking details."
    states = o.STATES
    select = ("shipment__customer", "leg", "origin", "destination", "operator", "author__user")
    search = (
        "number",
        "reference",
        "shipment__number",
        "shipment__customer_name",
        "booking",
        "operator__name",
        "origin__code",
        "destination__code",
        "lots__mark",
        "lots__box__code",
    )
    filters = {
        "customer": ("shipment__customer_id", "operator_id"),
        "station": ("origin_id", "destination_id"),
        "shipment": "shipment_id",
        "container": "lots__box_id",
        "consol": "shipment__consol_id",
        "leg": "leg_id",
    }
    columns = [
        "委托|Order",
        "客户|Customer",
        "单票|Shipment",
        "服务|Service",
        "发站|From",
        "到站|To",
        "时限 · 当地|Due · local",
        "受理号|Booking",
        "状态|State",
    ]

    def row(self, r):
        return [
            link(r, self.slug, "number", r.reference),
            r.shipment.customer_name,
            external(r.shipment, "shipments"),
            label(o.SERVICES[r.service]),
            c.station(r.origin),
            c.station(r.destination),
            c.here(r.destination, r.deadline),
            r.booking,
            state(r.state, o.STATES),
        ]

    def display(self, r):
        lots = list(o.lots(r))
        return page(
            order_details(r),
            *reservations(r),
            register_notes(r),
            stay_register(order=r),
            references(order=r),
            *distribution(r),
            *order_movement(r),
            content_table(r),
            ledger(r) if r.state != "void" else None,
            messages(r),
            metrics=[
                ("委托版次|Revision", r.revision),
                ("批次|Lots", len(lots)),
                ("件数|Pieces", sum(x.packages for x in lots)),
                ("含箱 kg|Gross incl. boxes kg", num(sum(x.gross for x in lots))),
            ],
            extra=dict(
                state=r.state,
                revision=r.revision,
                booking=r.booking,
                lots=[
                    dict(id=x.pk, mark=x.mark, packages=x.packages, gross=num(x.gross))
                    for x in lots
                ],
            ),
        )

    @command("new", "新建铁路委托|New booking", OPEN, create=True, style="primary")
    def new(self, r, d):
        return o.create(self, d)

    def downloads(self, r):
        if not r.revision:
            return {}
        return {
            "history": ("交运清单与回复记录|Submissions & replies", r.number + "-bookings.json")
        }

    def download(self, r, key):
        events = [
            dict(
                action=x.action,
                revision=x.revision,
                reference=x.reference,
                counterparty=x.counterparty,
                evidence=x.evidence,
                actor=x.actor.user.username,
                at=x.at.isoformat(),
                content=x.content,
            )
            for x in r.messages.select_related("actor__user").order_by("pk")
        ]
        return json.dumps(
            dict(
                order=r.number,
                version=r.version,
                reference=r.reference,
                operator=r.operator.number,
                events=events,
            ),
            ensure_ascii=False,
            indent=2,
        ).encode(), "application/json"

    def changes(self, r):
        values = o.conditions(r)
        values.update(
            corridor=[dict(station=i) for i in r.corridor],
            excluded=[dict(carrier=i) for i in r.excluded],
        )
        return [replace(f, default=values[f.key]) for f in TERMS] + [proof()]

    @command("terms", "更改期限与线路要求|Change route terms", "changes", when=o.draft)
    def terms(self, r, d):
        o.update(self, r, d)

    @command(
        "suggest",
        "从余量备货|Prepare from balance",
        LOT_HEADER,
        when=o.draft,
        style="ai",
        preview=True,
    )
    def suggest(self, r, d):
        return o.suggest(self, r, d)

    @command("lot", "登记货批|Add lot", CONTENTS, when=o.draft)
    def lot(self, r, d):
        o.add_lot(self, r, d)

    @command(
        "remove",
        "撤回货批|Remove lot",
        [ref("lot", "批次|Lot", LOT), proof()],
        when=o.draft,
        style="danger",
    )
    def remove(self, r, d):
        revise(d["lot"], reason=d["evidence"])
        record_event(self.req, d["lot"], "free", d["lot"].mark, reason=d["evidence"])

    @command(
        "submit",
        "登记交运申请|Log submission",
        c.TRACE,
        when=o.draft,
        style="primary",
        help="记录已向承运方递交的版本。系统不向外部发送。|Record a submission already made. No external transmission.",
    )
    def submit(self, r, d):
        o.submit(self, r, d)

    @command(
        "reply",
        "登记承运回复|Log response",
        [
            choice(
                "decision", "回复|Outcome", {"confirm": "受理|Accepted", "reject": "退回|Declined"}
            ),
            *c.TRACE,
        ],
        when=lambda r: r.state == "sent",
        style="primary",
    )
    def reply(self, r, d):
        o.reply(self, r, d)

    @command(
        "change",
        "登记改订或取消申请|Log change request",
        [
            choice("request", "申请|Request", {"amend": "改订|Amend", "cancel": "取消|Cancel"}),
            *c.TRACE,
        ],
        when=lambda r: r.state == "confirmed" and r.shipment.stage in o.OPEN_STAGES,
    )
    def change(self, r, d):
        o.request_change(self, r, d)

    @command(
        "resolution",
        "登记变更回执|Resolve request",
        [
            choice(
                "decision",
                "回复|Outcome",
                {"release": "同意解除原订|Release booking", "refuse": "保留原订|Keep original"},
            ),
            *c.TRACE,
        ],
        when=lambda r: r.state in ("changing", "cancelling"),
        style="primary",
    )
    def resolution(self, r, d):
        o.response(self, r, d)

    @command("void", "撤销未受理委托|Void draft", [proof()], when=o.draft, style="danger")
    def void(self, r, d):
        revise(r, state="void", reason=d["evidence"])

# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import record_event, revise
from ..boards.base import command, external, group, label, link, page, register, stamp, state, table
from ..boards.forms import Lookup, area, choice, code, count, flag, instant, lines, proof, ref
from ..boards.freight import DIRECTIONS, JOBS, PARTIES, qty
from ..boards.freight import amount_text as num
from ..models import CargoLine, Container
from ..movement import CONTAINERS
from . import common as c
from . import orders as o
from .load_board import plans
from .models import RiverLot, RiverNotice, RiverOrder
from .move_board import order_log
from .notice_board import handling
from .recovery_board import Disruption, register_log

BOX = Lookup(
    Container,
    ("code", "seal", "shipment__number"),
    lambda x: x.code + " · " + x.seal,
    lambda q, req, r: q.filter(shipment_id=r.shipment_id, returned=False) if r else q.none(),
)
CARGO = Lookup(
    CargoLine,
    ("goods", "sku", "lot", "hs_code"),
    lambda x: f"{x.goods} · {x.sku} · {x.packages} · {num(x.weight)} kg",
    lambda q, req, r: q.filter(shipment_id=r.shipment_id, void_reason="") if r else q.none(),
)
LOT = Lookup(
    RiverLot,
    ("mark", "code"),
    lambda x: x.mark + " · " + (x.code or num(x.gross) + " kg"),
    lambda q, req, r: q.filter(order=r, reason="") if r else q.none(),
)
TERMS = [
    code("reference", "委托号|Reference", 100),
    ref("operator", "受托承运方|Contract carrier", PARTIES),
    ref("origin", "起运码头|From", c.TERMINAL),
    ref("destination", "目的码头|To", c.TERMINAL),
    instant("ready", "就绪时间|Ready"),
    instant("deadline", "最晚到达|Due"),
    count("transfers", "允许转驳次数|Maximum transfers", 0, 4, default=0),
    area("instructions", "运输条件|Carriage conditions", 500),
    proof(),
]
MARK = code("mark", "货批标记|Lot mark", 70)
BOX_INFO = [
    ref("owner", "箱东|Container owner", PARTIES),
    qty("tare", "箱体自重 kg|Tare kg"),
    qty("gross_limit", "总重上限 kg|Maximum gross kg"),
]
ITEMS = lines(
    "items",
    "分批实装|Actual contents",
    [
        ref("cargo", "单票货项|Cargo line", CARGO, False),
        count("packages", "件数|Packages"),
        qty("weight", "重量 kg|Weight kg"),
        qty("volume", "体积 m³|Volume m³", 0, default=0),
    ],
    hi=200,
    hint="单票已有货物明细时逐行关联，否则货项留空。|Reference each cargo line if present, otherwise leave it blank.",
)


@register
class Orders(Disruption):
    slug = c.ORDERS
    model = RiverOrder
    title = "驳运委托|Barge orders"
    noun = "委托|Order"
    subtitle = "按内河运输段核实分批、实箱、空箱调拨与承运回执。|Allocate cargo and empty equipment by leg and reconcile carrier replies."
    states = o.STATES
    select = ("shipment", "customer", "leg", "origin", "destination", "operator")
    columns = [
        "委托|Order",
        "客户|Customer",
        "单票|Shipment",
        "服务|Service",
        "起运|From",
        "目的|To",
        "承运方|Carrier",
        "最晚到达|Deadline",
        "状态|State",
    ]
    search = (
        "number",
        "reference",
        "booking",
        "shipment__number",
        "customer__name",
        "operator__name",
        "origin__code",
        "destination__code",
    )
    filters = {
        "customer": ("customer_id", "operator_id", "lots__owner_id"),
        "shipment": "shipment_id",
        "consol": "shipment__consol_id",
        "container": "lots__box_id",
        "terminal": ("origin_id", "destination_id"),
        "box": "lots__code",
        "service": "service",
    }

    def row(self, r):
        return [
            link(r, self.slug, "number", r.reference),
            r.customer.name,
            external(r.shipment, "shipments") if r.shipment_id else "",
            label(o.SERVICES[r.service]),
            c.terminal(r.origin),
            c.terminal(r.destination),
            r.operator.name,
            stamp(r.deadline),
            state(r.state, o.STATES),
        ]

    def display(self, r):
        lots = list(r.lots.select_related("box", "owner").prefetch_related("parts").order_by("pk"))
        live = [x for x in lots if not x.reason]
        return page(
            group(
                "承运条件|Carriage",
                [
                    ("委托人|Principal", external(r.customer, "customers", "name")),
                    ("委托号|Reference", r.reference),
                    ("单票|Shipment", external(r.shipment, "shipments") if r.shipment_id else ""),
                    ("运输段|Leg", r.leg.sequence if r.leg_id else ""),
                    (
                        "业务方向|Direction",
                        label(DIRECTIONS[r.shipment.direction])
                        if r.shipment_id
                        else label(o.SERVICES["empty"]),
                    ),
                    ("服务|Service", label(o.SERVICES[r.service])),
                    ("承运方|Carrier", external(r.operator, "customers", "name")),
                    ("起点|Origin", c.terminal(r.origin)),
                    ("目的地|Destination", c.terminal(r.destination)),
                    ("就绪|Ready", c.here(r.origin, r.ready)),
                    ("最晚到达|Due", c.here(r.destination, r.deadline)),
                    ("转驳上限|Transfer limit", r.transfers),
                    ("承运确认号|Booking", r.booking),
                    ("说明|Instructions", r.instructions),
                    ("受托依据|Authority", r.evidence),
                ],
            ),
            table(
                "同段可用余量|Unallocated on this leg",
                ["货物|Goods", "件数|Pcs", "毛重 kg|Weight kg", "体积 m³|Volume m³"],
                [
                    [src.goods, values[0], num(values[1]), num(values[2])]
                    for src, values in o.remaining(r).values()
                ],
            )
            if r.shipment_id and r.state != "void"
            else None,
            table(
                "货批与设备|Lots and equipment",
                [
                    "标记|Mark",
                    "箱号|Box",
                    "箱东|Owner",
                    "箱型|Type",
                    "封志|Seal",
                    "插电|Powered",
                    "总重 kg|Gross kg",
                    "体积 m³|Volume m³",
                    "TEU",
                    "凭据|Evidence",
                    "撤销|Removed",
                ],
                [
                    [
                        x.mark,
                        external(x.box, "containers", "code") if x.box_id else x.code,
                        x.owner.name if x.owner_id else "",
                        x.equipment,
                        x.seal,
                        x.powered,
                        num(x.gross),
                        num(x.volume),
                        num(x.teu),
                        x.evidence,
                        x.reason,
                    ]
                    for x in lots
                ],
            ),
            table(
                "批内货项|Lot contents",
                ["货批|Lot", "货物|Goods", "件数|Pcs", "重量 kg|Weight kg", "体积 m³|Volume m³"],
                [
                    [x.mark, p.goods, p.packages, num(p.weight), num(p.volume)]
                    for x in live
                    for p in x.parts.all()
                ],
            )
            if r.shipment_id
            else None,
            *plans(r),
            register_log(r),
            *order_log(r),
            handling(
                RiverNotice.objects.filter(load__lot__order=r, load__active=True)
                .select_related("call__terminal", "load__lot")
                .order_by("load__hop__seq", "id")
            )
            if o.boxed(r)
            else None,
            table(
                "承运记录|Carrier log",
                [
                    "操作|Action",
                    "时间|Actual",
                    "参考号|Reference",
                    "经办|Operator",
                    "依据|Evidence",
                ],
                [
                    [
                        label(o.ACTIONS[x.kind]),
                        stamp(x.at),
                        x.reference,
                        x.actor.user.username,
                        x.evidence,
                    ]
                    for x in r.logs.select_related("actor__user").order_by("-pk")
                ],
            ),
            metrics=[
                ("货批|Lots", len(live)),
                ("含箱重 kg|Gross kg", num(sum(x.gross for x in live))),
                ("TEU", num(sum(x.teu for x in live))),
            ],
            extra=dict(
                state=r.state,
                booking=r.booking,
                plans=list(r.plans.values("id", "number", "state", "start", "end", "expected")),
                lots=[
                    dict(id=x.pk, mark=x.mark, code=x.code, gross=num(x.gross), teu=num(x.teu))
                    for x in live
                ],
            ),
        )

    @command(
        "new",
        "登记货运委托|New freight order",
        [
            ref("shipment", "单票|Shipment", JOBS),
            count(
                "sequence",
                "内河段序号|Inland leg",
                0,
                100,
                default=0,
                hint="全程内河且未分段时为零。|Use zero for an unsegmented inland job.",
            ),
            choice("service", "业务|Service", c.CARRIAGE),
            *TERMS,
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        return o.create(self, d)

    @command(
        "empty",
        "空箱调拨委托|New empty transfer",
        [ref("customer", "委托人|Principal", PARTIES), *TERMS],
        create=True,
    )
    def empty(self, r, d):
        return o.create(self, d)

    def lot_fields(self, r):
        detail = (
            [
                ref("box", "实箱|Container", BOX),
                *BOX_INFO,
                qty("extras", "材料附重 kg|Additional kg", 0, default=0),
                flag("powered", "需供电|Requires power"),
            ]
            if o.boxed(r)
            else []
        )
        return [MARK, *detail, ITEMS, proof()]

    @command(
        "remaining",
        "按余量分批|Use remaining cargo",
        [MARK],
        when=lambda r: o.draft(r) and not o.empty(r),
        preview=True,
        style="ai",
    )
    def remaining(self, r, d):
        return o.suggest(r, d)

    @command(
        "lot", "登记货批|Add cargo lot", "lot_fields", when=lambda r: o.draft(r) and not o.empty(r)
    )
    def lot(self, r, d):
        o.add_lot(self, r, d)

    @command(
        "unit",
        "登记空箱|Add empty container",
        [
            MARK,
            code("code", "箱号|Container ID", 16),
            choice("equipment", "箱型|Equipment", {k: k for k in CONTAINERS}),
            *BOX_INFO,
            proof(),
        ],
        when=lambda r: o.draft(r) and o.empty(r),
        style="primary",
    )
    def unit(self, r, d):
        o.add_lot(self, r, d)

    @command("remove", "撤销分批|Remove lot", [ref("lot", "货批|Lot", LOT), proof()], when=o.draft)
    def remove(self, r, d):
        x = d["lot"]
        revise(x, reason=d["evidence"])
        record_event(self.req, x, "remove", x.mark, reason=d["evidence"])

    @command(
        "submit", "登记已委托|Record booking request", c.RECEIPT, when=o.draft, style="primary"
    )
    def submit(self, r, d):
        o.instruction(self, r, "submit", d)

    @command(
        "accept",
        "承运确认|Carrier confirmation",
        [c.AT, code("reference", "承运确认号|Booking no.", 100), proof()],
        when=lambda r: r.state == "sent",
        style="primary",
    )
    def accept(self, r, d):
        o.instruction(self, r, "accept", d)

    @command("reject", "退回委托|Decline booking", c.RECEIPT, when=lambda r: r.state == "sent")
    def reject(self, r, d):
        o.instruction(self, r, "reject", d)

    @command(
        "recall",
        "登记申请撤销|Request cancellation",
        c.RECEIPT,
        when=lambda r: r.state == "confirmed",
        style="danger",
    )
    def recall(self, r, d):
        o.instruction(self, r, "recall", d)

    @command(
        "response",
        "撤销答复|Cancellation reply",
        [
            choice(
                "decision", "答复|Reply", {"cancel": o.ACTIONS["cancel"], "keep": o.ACTIONS["keep"]}
            ),
            *c.RECEIPT,
        ],
        when=lambda r: r.state == "cancelling",
        style="primary",
    )
    def response(self, r, d):
        o.instruction(self, r, d["decision"], d)

    @command("void", "作废委托|Void order", [proof()], when=o.draft, style="danger")
    def void(self, r, d):
        o.instruction(self, r, "void", d)

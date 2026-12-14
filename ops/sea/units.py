# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal

from django.utils import timezone

from .. import operator_hooks as optional
from ..access import LEADS, record_event, revise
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
from ..boards.duties import request_action, resolve_action
from ..boards.forms import choice, code, flag, instant, number, pair, proof, text
from ..boards.freight import amount_text as fmt
from ..boards.freight import ensure
from ..models import Stage
from . import collection, weighing
from .loads import (
    EVENTS,
    STATUS,
    active,
    event,
    expected,
    load,
    max_payload,
    pack,
    pack_fields,
    sources,
    suggest,
    validate_total,
)
from .models import SeaClaim, SeaUnit
from .planning import current
from .receiving import tally, tally_fields
from .service import changed
from .weighing import mass, mass_table

STAMP = [
    instant("at", "发生时间|Occurred at"),
    text("station", "实际地点|Location", 120),
    proof("交接或场站凭据|Handling receipt"),
]


def unit_fields(r):
    items = current(r)
    return [
        *(
            [
                choice(
                    "part",
                    "整箱所属单票|FCL shipment",
                    {
                        p.pk: f"{p.shipment.number} · {p.shipment.quantity} × {r.equipment}"
                        for p in items
                    },
                )
            ]
            if r.service == "fcl"
            else []
        ),
        code("code", "箱号或非箱批次号|Container or lot ID", 32),
        number("tare", "空箱重 kg，非箱填 0|Tare kg or zero for lots", 0),
        number("gross_limit", "额定总重上限 kg|Rated gross limit kg"),
        number("cube_limit", "可用体积 m³|Volume limit m³"),
        instant("at", "接箱或接货时间|Received at"),
        proof("设备或接货凭证|Equipment or receipt evidence"),
    ]


def unit_table(r):
    if r.partner_space:
        return table(
            "代理预报单元|Advised units",
            ["箱号或批次|Unit", "箱型或批次类型|Equipment or lot", "封志|Seal", "状态|Status"],
            [
                [link(u, "sea-units", "code"), u.equipment, u.seal, state(u.state, STATUS)]
                for u in r.units.order_by("pk")
            ],
        )
    return table(
        "实际装载单元|Physical units",
        ["箱号或批次|Unit", "封志|Seal", "自重 kg|Tare", "额定总重 kg|Max gross", "状态|Status"],
        [
            [
                link(u, "sea-units", "code"),
                u.seal,
                fmt(u.tare),
                fmt(u.gross_limit),
                state(u.state, STATUS),
            ]
            for u in r.units.order_by("pk")
        ],
    )


def unit_open(u):
    return u.state == "open" and u.booking.state == "confirmed"


def activity(board, u, target, d, *, transfer=False):
    detail = {}
    rows = list(active(u))
    jobs = {x.part.shipment for x in rows}
    at = d["at"]
    if target in ("aboard", "landed", "out"):
        from ..advance.guards import guard as advance

        checked = set()
        for j in jobs:
            advance(j, "load" if target == "aboard" else "arrive", at, checked)
    if target in ("aboard", "out"):
        from ..controls.service import guard

        for j in jobs:
            guard(j, day=timezone.localdate(at))
    if target == "aboard":
        from ..liner.space import forwarding_guard

        forwarding_guard(u.booking, "board")
        from ..dossiers.declaration import checkpoint

        for item in jobs:
            checkpoint(item, at, depart=True)
        if u.booking.service != "loose":
            m = mass(u)
            ensure(m and m.status == "accepted", "托运人核实总重和承运人、码头双回执尚未收齐。")
            ensure(max(m.carrier_at, m.terminal_at) <= at, "装船早于总重接收时间。")
        ensure(not changed(u.booking), "请先核对订舱变更。")
        for j in jobs:
            ensure(j.stage not in (Stage.DRAFT, Stage.CANCELLED), "请先在单票确认订舱。")
            from ..brokerage.guards import check_movement

            check_movement(j, "export", at)
            validate_total(j)
    if target == "landed":
        ensure(
            not u.booking.voyage_events.filter(at__gt=at).exists(),
            "卸船不得早于实际开航或到港回执。",
        )
        for j in jobs:
            ensure(
                j.milestones.filter(
                    stage=Stage.DEPARTED, occurred_on__lte=timezone.localdate(at)
                ).exists(),
                "卸船前须核对单票实际启运日期。",
            )
    if target == "out":
        detail = collection.check_exit(u, sorted(jobs, key=lambda j: j.pk), d, transfer=transfer)
    if target == "returned":
        ensure(
            not SeaClaim.objects.filter(item__unit=u, state="open").exists(),
            "请先解决未复核的点收差异。",
        )
        if u.container_id:
            optional.container(u.workspace, u.container)
            revise(u.container, returned=True)
            record_event(
                board.req, u.container, "release", u.code, reason=d["evidence"], unit=u.number
            )
    event(board, u, target, at, d["evidence"], d["station"], **detail)
    if transfer:
        collection.follow_up(board, u)
    revise(u, state=target)
    if target == "landed":
        resolve_action(board.req, weighing.path(u), "discharge", d["evidence"])
        request_action(
            board.req,
            weighing.path(u),
            "unpack",
            f"安排提货与点收 · {u.code}",
            u.booking.number,
            urgent=False,
        )
    elif target == "returned":
        resolve_action(board.req, weighing.path(u), "return", d["evidence"])


@register
class Units(weighing.Weighing):
    module = "ocean"
    slug = "sea-units"
    title = "装拆箱与核实总重|Containers & VGM"
    noun = "装载单元|Unit"
    subtitle = "跟踪实装、交接、称量和目的站点收|Packing, verified mass, handovers and receiving"
    model = SeaUnit
    states = STATUS
    select = ("booking__consol", "container", "part__shipment")
    search = (
        "number",
        "code",
        "seal",
        "booking__number",
        "booking__carrier_ref",
        "contents__part__shipment__number",
        "booking__consol__mbl",
    )
    filters = {
        "shipment": ("part__shipment_id", "contents__part__shipment_id"),
        "booking": "booking_id",
        "consol": "booking__consol_id",
        "container": "container_id",
        "customer": "contents__part__shipment__customer_id",
    }
    columns = (
        "单元|Unit",
        "订舱|Booking",
        "封志|Seal",
        "件数|Pieces",
        "货重 kg|Cargo kg",
        "核实 kg|VGM",
        "状态|State",
    )

    def headline(self, u):
        return f"{u.code} · {u.number}"

    def row(self, u):
        m = mass(u)
        cargo = load(u)
        return [
            link(u, self.slug, "code", u.number),
            link(u.booking, "ocean-bookings"),
            u.seal,
            cargo.pieces,
            fmt(cargo.weight),
            fmt(m.kg) if m else "",
            state(u.state, STATUS),
        ]

    def display(self, u):
        cargo = load(u)
        m = mass(u)
        alerts = []
        if u.state == "advised":
            alerts.append(
                note(
                    "请在海运订舱凭代理或承运人回执核实上游装船。|Verify origin loading on the booking against actual evidence.",
                    "info",
                    f"/work/ocean-bookings/{u.booking_id}",
                )
            )
        if weighing.can_weigh(u) and (not m or m.status != "accepted"):
            alerts.append(
                note(
                    "装船前须核对托运人签署的核实总重及承运人、码头接收记录。|Verify the signed mass and both receipts before loading on board.",
                    "warning",
                )
            )
        info = group(
            "箱货与交接|Equipment and load",
            [
                ("订舱|Booking", link(u.booking, "ocean-bookings")),
                ("承运凭证|Carrier reference", u.booking.carrier_ref),
                ("实际箱型|Equipment", u.equipment),
                (
                    "标签|Unit",
                    external(u.container, "containers", "code") if u.container_id else u.code,
                ),
                ("封志|Seal", u.seal),
                *(
                    [
                        (
                            "来源|Source",
                            label("代理清单 · 无本地装箱|Partner manifest · no local stuffing"),
                        )
                    ]
                    if u.advised_equipment
                    else [
                        ("自重 kg|Tare", fmt(u.tare)),
                        ("附加材料 kg|Other materials", fmt(u.extras)),
                        ("额定总重上限 kg|Max gross", fmt(u.gross_limit)),
                        ("装箱汇总 kg|Computed gross", fmt(expected(u))),
                        ("核实总重 kg|VGM", fmt(m.kg) if m else ""),
                        ("称量凭据状态|VGM status", state(m.status, weighing.STATES) if m else ""),
                    ]
                ),
                ("接收依据|Receipt", u.receipt),
            ],
        )
        records = list(active(u))
        claims = {c.item_id: c for c in SeaClaim.objects.filter(item__unit=u)}
        manifest = table(
            "预报与点收清单|Manifest and outturn"
            if u.advised_equipment
            else "实装与点收清单|Stuffing list and outturn",
            [
                "单票|Job",
                "品名|Goods",
                "SKU",
                "唛头|Marks",
                "包装件数|Packages",
                "毛重 kg|Weight",
                "体积 m³|Volume",
                "预报时间|Advised" if u.advised_equipment else "实装时间|Packed",
                "凭据|Receipt",
                "实收|Received",
                "破损|Damaged",
                "差异|Exception",
            ],
            [
                [
                    external(a.part.shipment, "shipments"),
                    a.line.goods if a.line else a.part.shipment.goods,
                    a.line.sku if a.line else "",
                    a.marks,
                    a.packages,
                    fmt(a.weight),
                    fmt(a.volume),
                    stamp(a.at),
                    a.receipt,
                    a.received,
                    a.damaged,
                    link(claims[a.pk], "sea-claims") if a.pk in claims else "",
                ]
                for a in records
            ],
        )
        out = table(
            "累计可装余量|Outstanding across units",
            ["单票|Shipment", "品名|Item", "余件|Pieces", "余重 kg|Weight", "余积 m³|Volume"],
            [
                [
                    external(j.part.shipment, "shipments"),
                    j.line.goods if j.line else j.part.shipment.goods,
                    j.left.pieces,
                    fmt(j.left.weight),
                    fmt(j.left.volume),
                ]
                for j in sources(u)
                if j.left.pieces
            ],
        )
        history = table(
            "单元动态|Unit events",
            ["发生|Occurred", "事件|Event", "地点|Place", "凭证|Evidence", "经办|By"],
            [
                [stamp(e.at), label(EVENTS[e.stage]), e.station, e.evidence, e.actor.user.username]
                for e in u.events.select_related("actor__user").order_by("-at", "-pk")
            ],
        )
        removed = table(
            "撤销明细|Reversed lines",
            ["单票|Shipment", "包装件数|Pieces", "原始凭证|Original", "撤销依据|Reason"],
            [
                [external(x.part.shipment, "shipments"), x.packages, x.receipt, x.voided]
                for x in u.contents.exclude(voided="").select_related("part__shipment")
            ],
        )
        return page(
            info,
            collection.readiness(u),
            collection.receipt_section(u),
            manifest,
            out if u.state == "open" else None,
            mass_table(u) if u.booking.service != "loose" and not u.advised_equipment else None,
            history,
            removed if removed["rows"] else None,
            notes=alerts,
            metrics=[
                ("件数|Packages", cargo.pieces),
                ("货重 kg|Weight", fmt(cargo.weight)),
                ("体积 m³|Cube", fmt(cargo.volume)),
                ("来源|Source", u.booking.partner.name)
                if u.advised_equipment
                else ("剩余载重 kg|Free payload", fmt(max_payload(u) - cargo.weight - u.extras)),
            ],
            prints=[
                dict(
                    title=pair(
                        "代理预报清单|Partner manifest"
                        if u.advised_equipment
                        else "装载清单|Loading list"
                    ),
                    code=u.code,
                    sections=[info, manifest],
                    footer=pair(
                        "仅供预报核对|Manifest reconciliation"
                        if u.advised_equipment
                        else "仅供配载核对|Load reconciliation"
                    ),
                )
            ]
            if records
            else [],
            extra={
                "state": u.state,
                "total": cargo.payload(),
                "vgm": m.status if m else None,
                "container": u.container_id,
                "items": [x.pk for x in records],
                "claims": [x.pk for x in claims.values()],
            },
        )

    @command(
        "plan",
        "建议分装|Suggest allocation",
        [flag("split", "允许按件拆分同一行|Allow splitting a row by pieces", True)],
        when=unit_open,
        preview=True,
        style="ai",
    )
    def plan(self, u, d):
        return suggest(u, d)

    def pack_fields(self, u):
        return pack_fields(u)

    @command("pack", "确认装入|Record loaded goods", "pack_fields", when=unit_open, style="primary")
    def pack(self, u, d):
        pack(self, u, d)

    def remove_fields(self, u):
        return [
            choice(
                "row",
                "装入明细|Load",
                {
                    x.pk: f"{x.part.shipment.number} · {x.marks} · {x.packages} pcs"
                    for x in active(u)
                },
            ),
            instant("at", "撤销时间|Reversed at"),
            proof("撤销记录|Reversal evidence"),
        ]

    @command(
        "unpack",
        "撤销装入|Reverse loading",
        "remove_fields",
        when=lambda u: unit_open(u) and active(u).exists(),
        style="danger",
    )
    def unpack(self, u, d):
        e = active(u).get(pk=d["row"])
        revise(e, voided=d["evidence"])
        event(self, u, "unpack", d["at"], d["evidence"], item=e.pk)
        revise(u.booking)

    @command(
        "seal",
        "完成封装|Seal unit",
        [
            instant("at", "封装时间|Sealed at"),
            text("seal", "封志号，非箱可空|Seal, optional for lots", 40, False),
            number("extras", "附加材料重量 kg|Other material kg", 0, default="0"),
            proof("封装凭证|Packing evidence"),
        ],
        when=lambda u: unit_open(u) and active(u).exists(),
    )
    def seal(self, u, d):
        ensure(d["seal"] or u.booking.service == "loose", "请提供封志号。")
        ensure(load(u).weight + d["extras"] <= max_payload(u), "货物及材料合计超过可用载重。")
        if u.container_id:
            if u.container.seal != d["seal"]:
                optional.container(u.workspace, u.container, road=False)
            revise(u.container, seal=d["seal"])
            record_event(self.req, u.container, "seal", u.code, seal=d["seal"])
        event(self, u, "sealed", d["at"], d["evidence"], seal=d["seal"], extras=fmt(d["extras"]))
        revise(u, state="sealed", seal=d["seal"], extras=d["extras"])
        weighing.task(self.req, u, "documents")

    @command(
        "reopen",
        "重新启封|Reopen",
        [instant("at", "启封时间|Opened at"), proof("授权及旧封志处理|Seal authority")],
        roles=LEADS,
        when=lambda u: u.state == "sealed" and u.booking.state == "confirmed",
        style="danger",
    )
    def unseal(self, u, d):
        from .instructions import PROTECTED

        ensure(
            not u.booking.bills.filter(state__in=PROTECTED).exists(), "请先处理已核稿的运输单据。"
        )
        ensure(not u.assessments.exclude(state="void").exists(), "请先撤销关联用箱核对单。")
        ensure(not mass(u), "先撤回本次核实总重并保留更正凭证。")
        ensure(
            all(a.part.shipment.stage in (Stage.BOOKED, Stage.DRAFT) for a in active(u)),
            "已推进作业，不能直接启封。",
        )
        if u.container_id:
            optional.container(u.workspace, u.container, road=False)
            revise(u.container, seal="")
        event(self, u, "reopen", d["at"], d["evidence"])
        weighing.clear(self.req, u, d["evidence"])
        revise(u, state="open", seal="", extras=Decimal(0))

    @command("gate", "登记进场|Gate in", STAMP, when=lambda u: u.state == "sealed", style="primary")
    def gate(self, u, d):
        activity(self, u, "gated", d)

    @command(
        "board",
        "确认装船|Confirm on board",
        STAMP,
        when=lambda u: u.state == "gated",
        style="primary",
    )
    def board(self, u, d):
        activity(self, u, "aboard", d)

    @command(
        "land", "登记卸船|Discharge", STAMP, when=lambda u: u.state == "aboard", style="primary"
    )
    def land(self, u, d):
        activity(self, u, "landed", d)

    @command(
        "out",
        "登记提离|Gate out",
        STAMP,
        when=lambda u: u.state == "landed",
        style="primary",
        help="整箱逐票核对放货。拼箱和散货提离后仍须逐票核对分单交付。|Check orders per FCL shipment. A consolidated exit still needs individual handover checks.",
    )
    def out(self, u, d):
        activity(self, u, "out", d)

    @command(
        "transfer",
        "登记监管转场|Controlled transfer",
        [*STAMP, *collection.TRANSFER],
        roles=LEADS,
        when=collection.may_transfer,
        help="限有外部授权的受监管移交。保留相应单票的清关、放货和签收步骤。|Only for an externally authorized movement under supervision. Clearance and delivery remain separate.",
    )
    def transfer(self, u, d):
        activity(self, u, "out", d, transfer=True)

    def transfer_receipt(self, u):
        return collection.receipt_fields(u)

    @command(
        "custody",
        "核对转场接收|Confirm custody receipt",
        "transfer_receipt",
        when=collection.pending,
        style="primary",
    )
    def custody(self, u, d):
        collection.receive(self, u, d)

    def tally_fields(self, u):
        return tally_fields(u)

    @command(
        "receive",
        "拆箱点收|Unpack and tally",
        "tally_fields",
        when=lambda u: u.state == "out" and not collection.pending(u),
        style="primary",
    )
    def tally(self, u, d):
        tally(self, u, d)
        resolve_action(self.req, weighing.path(u), "unpack", d["evidence"])
        if u.booking.service != "loose":
            request_action(
                self.req,
                weighing.path(u),
                "return",
                f"核实还箱回执 · {u.code}",
                u.booking.number,
                urgent=False,
            )

    @command(
        "return",
        "确认还箱|Return empty",
        STAMP,
        when=lambda u: u.state == "stripped",
        style="primary",
    )
    def return_empty(self, u, d):
        activity(self, u, "returned", d)

    @command(
        "void",
        "撤销单元|Release empty unit",
        [proof("撤销依据|Authority")],
        when=lambda u: unit_open(u) and not active(u).exists(),
        style="danger",
    )
    def void(self, u, d):
        if u.container_id and u.created_box:
            optional.container(u.workspace, u.container)
            revise(u.container, returned=True)
            record_event(self.req, u.container, "release", u.code, reason=d["evidence"])
        event(self, u, "void", timezone.now(), d["evidence"])
        revise(u, state="void")
        revise(u.booking)

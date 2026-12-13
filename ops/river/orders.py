# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Shipment shares, physical lots and carrier acknowledgements for inland transport."""

from decimal import Decimal

from django.utils import timezone

from ..access import record_event, revise
from ..boards.base import option, suggestions, table
from ..boards.freight import amount_text as num
from ..boards.freight import ensure
from ..freight import verify_cargo, verify_legs
from ..models import Container, Stage
from ..movement import CONTAINERS, Mode
from ..sea.loads import box_code
from ..sea.models import SeaUnit
from ..totals import fixed_totals
from . import common as c
from .models import RiverLot, RiverOrder, RiverOrderLog, RiverPart

SERVICES = {**c.CARRIAGE, "empty": "空箱调拨|Empty repositioning"}
STATES = {
    "draft": "准备中|Draft",
    "sent": "待受理|Requested",
    "confirmed": "已受理|Confirmed",
    "cancelling": "待撤销|Cancellation pending",
    "planned": "已配载|Allocated",
    "moving": "运输中|Moving",
    "stranded": "待改配|Awaiting recovery",
    "arrived": "已到站|Arrived",
    "done": "已交清|Delivered",
    "void": "已撤销|Cancelled",
}
ACTIONS = {
    "submit": "委托已送|Submitted",
    "accept": "承运受理|Confirmed",
    "reject": "拒绝|Declined",
    "recall": "申请撤销|Recall",
    "cancel": "撤销确认|Cancelled",
    "keep": "保持原订|Original stands",
    "void": "作废|Voided",
}
DIMS = ("packages", "weight", "volume")
OPEN = (Stage.DRAFT, Stage.BOOKED)
BOOKED = ("confirmed", "planned", "moving", "arrived", "done")
LIVE = ("draft", "sent", "confirmed", "cancelling", "planned", "moving", "stranded", "arrived")
ZERO = (0, 0, 0)


def draft(r):
    return r.state == "draft"


def boxed(r):
    return r.service in ("box", "empty")


def empty(r):
    return r.service == "empty"


def service(r):
    return "box" if boxed(r) else r.service


def current(r):
    return r.lots.filter(reason="").select_related("box", "owner").order_by("id")


def active(job):
    return job.river_orders.exclude(state="void")


def siblings(r):
    return active(r.shipment).filter(leg_id=r.leg_id)


def categories(r):
    if empty(r):
        return set()
    return {
        r.shipment.category,
        *r.shipment.cargo_lines.filter(void_reason="").values_list("category", flat=True),
    }


def check_terms(r):
    ensure(r.origin != r.destination, "起讫码头不能相同。")
    ensure(r.ready < r.deadline, "就绪时间应早于最晚到达。")
    ensure(r.operator.active and r.customer.active, "请核实承运方与委托人。")
    kinds = categories(r)
    for t in (r.origin, r.destination):
        c.valid_terminal(t, service(r))
        ensure(kinds <= set(t.categories), t.code + " · 货类超出核准范围。")
    if empty(r):
        return
    from ..carriage.guards import operator

    j = r.shipment
    operator(j, "main", r.leg)
    verify_cargo(j)
    verify_legs(j)
    ensure(
        j.customer == r.customer and j.goods and j.weight and j.packages,
        "请核对单票委托人、品名、件数和毛重。",
    )
    ensure((j.equipment in CONTAINERS) == boxed(r), "整箱单票请选集装箱，非箱请核对业务类型。")
    ensure(boxed(r) or j.volume, "非箱货请补充单票体积。")
    ensure(
        not j.ready_on or j.ready_on <= c.local(r.origin, r.ready).date(), "就绪时间早于备货日。"
    )
    leg = r.leg
    if leg:
        ensure(
            leg.shipment_id == j.pk
            and not leg.void_reason
            and leg.mode == Mode.RIVER
            and not hasattr(leg, "passage"),
            "请选择本票未被枢纽接管的内河运输段。",
        )
        legs = j.legs.filter(void_reason="")
        before = legs.filter(sequence=leg.sequence - 1).first()
        after = legs.filter(sequence=leg.sequence + 1).first()
        ensure(
            (not before or r.ready >= before.arrive_at)
            and (not after or r.deadline <= after.depart_at),
            "与前后段交接时间冲突。",
        )
    else:
        ensure(
            j.mode == Mode.RIVER and not j.legs.filter(void_reason="").exists(),
            "全程内河且未分段才可使用零段序。",
        )
    target = leg or j
    ensure(
        (target.origin, target.destination) == (r.origin.place, r.destination.place),
        "码头与承运区间不符。",
    )


def create(board, d):
    j = d.get("shipment")
    if j:
        ensure(
            j.stage in OPEN and not j.order_batches.filter(state="reserved").exists(),
            "请先完成货物分配并在运输前办理。",
        )
        seq = d.pop("sequence")
        leg = j.legs.filter(sequence=seq, void_reason="").first() if seq else None
        ensure(not seq or leg, "未找到对应运输段。")
        d.update(leg=leg, customer=j.customer)
    else:
        d.update(service="empty")
    check_terms(RiverOrder(workspace=board.ws, **d))
    r = board.add(RiverOrder, "IWO", author=board.req.member, **d)
    if j:
        revise(j)
        record_event(board.req, j, "river_order", reference=r.number, sequence=seq)
    return r


def difference(values, assigned):
    return tuple(x - y for x, y in zip(values, assigned, strict=True))


def remaining(r):
    if empty(r):
        return {}
    job = r.shipment
    sources = {x.pk: x for x in job.cargo_lines.filter(void_reason="").order_by("pk")} or {
        None: job
    }
    totals = fixed_totals(
        RiverPart.objects.filter(lot__order__in=siblings(r), lot__reason=""), "cargo_id", *DIMS
    )
    ensure(set(totals) <= sources.keys(), "原始货物已变动。")
    return {
        i: (source, difference([getattr(source, k) or 0 for k in DIMS], totals.get(i, ZERO)))
        for i, source in sources.items()
    }


def balance(r, complete=False):
    if empty(r):
        return
    for source, values in remaining(r).values():
        p, w, v = values
        ensure(
            min(values) >= 0 and (not any(values) or p and w and (boxed(r) or v)),
            source.goods + " · 超出本段货量或剩余件重尺不完整。",
        )
        ensure(not complete or not any(values), "本段仍有货物未分配。")
    if boxed(r):
        n = RiverLot.objects.filter(order__in=siblings(r), reason="").count()
        ensure(
            n <= r.shipment.quantity and (not complete or n == r.shipment.quantity),
            "箱量与单票不符。",
        )


def empty_free(ws, code):
    ensure(
        not Container.objects.filter(workspace=ws, code=code, returned=False).exists(),
        "此箱已用于单票。",
    )
    ensure(
        not SeaUnit.objects.filter(workspace=ws, code=code)
        .exclude(state__in=("returned", "void"))
        .exists(),
        "此箱已用于海运作业。",
    )


def check_unit(lot):
    r = lot.order
    if not boxed(r):
        ensure(
            not any(
                (
                    lot.box_id,
                    lot.owner_id,
                    lot.tare,
                    lot.extras,
                    lot.gross_limit,
                    lot.powered,
                    lot.code,
                )
            ),
            "非箱货无需提供箱资料。",
        )
        return
    ensure(
        lot.owner_id and lot.owner.active and lot.tare and lot.gross <= lot.gross_limit,
        "请核实箱东、自重及总重上限。",
    )
    ensure(not lot.powered or lot.equipment.endswith("RF"), "供电要求应对应冷藏箱。")
    if empty(r):
        empty_free(r.workspace, lot.code)
    else:
        box = lot.box
        ensure(
            box
            and box.shipment_id == r.shipment_id
            and not box.returned
            and box.code == lot.code
            and box.seal
            and box.seal == lot.seal,
            "实箱、单票与封志不一致。",
        )
        ensure(
            not box.river_lots.filter(order__in=siblings(r), reason="").exclude(pk=lot.pk).exists(),
            "此箱已在本段分配。",
        )
        u = box.unit_records.exclude(state__in=("returned", "void")).first()
        if u:
            ensure(
                u.seal == lot.seal
                and u.tare == lot.tare
                and u.extras == lot.extras
                and u.gross_limit >= lot.gross_limit,
                "海运箱体、封志或限额不一致。",
            )


def add_lot(board, r, d):
    check_terms(r)
    parts = []
    if empty(r):
        from .guards import protect_empty

        d["code"] = box_code(d["code"])
        protect_empty(board.ws, d["code"])
    else:
        rows = d.pop("items")
        sources = remaining(r)
        ensure(len(rows) == len({x["cargo"] for x in rows}), "每批同一货项请合并填写。")
        for row in rows:
            key = row["cargo"].pk if row["cargo"] else None
            ensure(key in sources, "请按本票货项分配，未拆货项请留空。")
            src, available = sources[key]
            ensure(min(difference(available, [row[k] for k in DIMS])) >= 0, "超出本段可用货物量。")
            ensure(boxed(r) or row["volume"], "非箱货须提供体积。")
            parts.append(
                RiverPart(workspace=board.ws, goods=src.goods, category=src.category, **row)
            )
        d.update(
            {k: sum(getattr(p, k) for p in parts) for k in DIMS},
            categories=sorted({r.shipment.category, *[p.category for p in parts]}),
        )
        if boxed(r):
            box = d["box"]
            ensure(box, "请选择已登记的实箱。")
            d.update(code=box_code(box.code), seal=box.seal, equipment=r.shipment.equipment)
    if boxed(r):
        d.update(teu=Decimal({"20": "1", "40": "2", "45": "2.25"}[d["equipment"][:2]]))
    attrs = dict(order=r, actor=board.req.member, **d)
    check_unit(RiverLot(workspace=board.ws, **attrs))
    lot = board.add(RiverLot, **attrs)
    for p in parts:
        p.lot = lot
    RiverPart.objects.bulk_create(parts)
    balance(r)
    record_event(board.req, lot, "river_reserve", lot.mark, order=r.number, code=lot.code)


def suggest(r, d):
    items = []
    rows = []
    for pk, (src, values) in remaining(r).items():
        if not values[0]:
            continue
        item = dict(packages=values[0], weight=num(values[1]), volume=num(values[2]))
        items.append(dict(cargo=pk, **item))
        rows.append([src.goods, *item.values()])
    ensure(items and len(items) <= 200, "请核实尚可分配的货物，超过 200 项请分批登记。")
    return suggestions(
        "lot",
        [
            option(
                "按余量分批|Use remaining cargo",
                "可在确认前核对实装并拆减数量。|Check and adjust actual quantities before saving.",
                dict(items=items, **d),
                [
                    table(
                        "同段可用|Remaining on segment",
                        ["品名|Goods", "件数|Packages", "重量 kg|Weight kg", "体积 m³|Volume m³"],
                        rows,
                    )
                ],
            )
        ],
        "已扣减本段各委托的有效分配。|Deducts all active allocations on this segment.",
    )


def validate(r):
    check_terms(r)
    lots = list(current(r))
    ensure(lots, "请先登记货批或空箱。")
    for x in lots:
        check_unit(x)
    balance(r)
    return lots


def instruction(board, r, kind, d):
    at = d.get("at", timezone.now())
    previous = r.logs.order_by("-pk").first()
    c.actual(at, previous.at if previous else None)
    if kind == "recall" and r.shipment_id:
        ensure(r.shipment.stage in OPEN, "单票已进入运输作业，请走异常处理。")
    changes = {}
    if kind in ("submit", "accept"):
        lots = validate(r)
        ensure(at <= r.deadline, "申请或确认已晚于交付时限。")
        changes = {"lots": [x.pk for x in lots]}
    state = {
        "submit": "sent",
        "accept": "confirmed",
        "reject": "draft",
        "recall": "cancelling",
        "cancel": "void",
        "keep": "confirmed",
        "void": "void",
    }[kind]
    board.add(
        RiverOrderLog,
        order=r,
        actor=board.req.member,
        at=at,
        kind=kind,
        reference=d.get("reference", ""),
        evidence=d["evidence"],
        details=changes,
    )
    if kind == "accept":
        revise(r, state=state, booking=d["reference"], confirmed=at)
    else:
        revise(r, state=state)
    if state == "void" and r.shipment_id:
        revise(r.shipment)
        record_event(
            board.req, r.shipment, "river_void", reference=r.number, evidence=d["evidence"]
        )

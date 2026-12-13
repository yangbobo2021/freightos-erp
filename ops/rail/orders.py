# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Carrier bookings and exact job quantities for one rail segment."""

from ..access import record_event, revise
from ..boards.base import option, route, suggestions, table
from ..boards.duties import request_action, resolve_action
from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, ensure
from ..freight import verify_cargo, verify_legs
from ..models import Stage
from ..movement import CONTAINERS, Mode
from ..totals import fixed_totals
from . import common as c
from .models import RailLot, RailMessage, RailOrder, RailPart, RailStation

SERVICES = {
    "full": c.SERVICES["full"],
    "group": "车组|Wagon group",
    "part": c.SERVICES["part"],
    "train": c.SERVICES["train"],
    "box": c.SERVICES["box"],
}
STATES = {
    "draft": "准备中|Draft",
    "sent": "等待承运回复|Submitted",
    "confirmed": "已受理|Confirmed",
    "changing": "等待改订回复|Amendment pending",
    "cancelling": "等待取消回复|Cancellation pending",
    "planned": "已配载|Allocated",
    "moving": "运输中|Moving",
    "arrived": "已到站|At destination",
    "done": "交接结清|Handover closed",
    "void": "已取消|Cancelled",
}
ACTIONS = {
    "submit": "交运申请|Submitted",
    "confirm": "受理|Accepted",
    "reject": "退回|Declined",
    "amend": "申请改订|Amendment requested",
    "cancel": "申请取消|Cancellation requested",
    "changed": "同意改订|Amendment released",
    "cancelled": "同意取消|Cancelled",
    "refuse": "保持原订|Original stands",
}
APPROVED = ("confirmed", "planned", "moving", "arrived", "done")
DIMS = ("packages", "weight", "volume")
OPEN_STAGES = (Stage.DRAFT, Stage.BOOKED)


def draft(r):
    return r.state == "draft"


def active(job):
    return job.rail_orders.exclude(state="void")


def siblings(r):
    return active(r.shipment).filter(leg_id=r.leg_id)


def lots(r):
    return r.lots.filter(reason="").select_related("box").order_by("id")


def amounts(v):
    return tuple(getattr(v, k) or 0 for k in DIMS)


def subtract(left, allocated):
    return tuple(x - y for x, y in zip(left, allocated, strict=True))


def remaining(r):
    job = r.shipment
    sources = {x.pk: x for x in job.cargo_lines.filter(void_reason="").order_by("pk")} or {
        None: job
    }
    used = fixed_totals(
        RailPart.objects.filter(lot__order__in=siblings(r), lot__reason=""), "cargo_id", *DIMS
    )
    ensure(set(used) <= set(sources), "货源明细已变化。")
    return {i: (src, subtract(amounts(src), used.get(i, (0, 0, 0)))) for i, src in sources.items()}


def boxed(r):
    return r.shipment.equipment in CONTAINERS


def capabilities(r):
    kinds = {"full" if r.service == "group" else r.service}
    if boxed(r):
        kinds.add("box")
    return kinds


def scope(r):
    return set(r.shipment.cargo_lines.filter(void_reason="").values_list("category", flat=True)) | {
        r.shipment.category
    }


def check_stations(r, categories):
    for s in (r.origin, r.destination):
        c.valid_station(s, services=capabilities(r), categories=categories)
    if r.corridor:
        for s in RailStation.objects.filter(workspace=r.workspace, pk__in=r.corridor):
            c.valid_station(s)


def check_terms(r):
    from ..carriage.guards import operator

    job = r.shipment
    operator(job, "main", r.leg)
    verify_legs(job)
    verify_cargo(job)
    ensure(job.packages and job.weight and job.goods, "请在单票注明品名、件数和毛重。")
    ensure(job.customer.active and r.operator.active, "请核实委托客户及铁路运营企业。")
    ensure(r.origin != r.destination, "起讫货站不能相同。")
    ensure(r.ready < r.deadline, "交付时限应晚于就绪。")
    ensure(
        not job.ready_on or c.local(r.origin, r.ready).date() >= job.ready_on,
        "就绪早于单票备货日。",
    )
    if r.leg_id:
        leg = r.leg
        ensure(
            leg.shipment_id == job.pk
            and not leg.void_reason
            and leg.mode == Mode.RAIL
            and not hasattr(leg, "passage"),
            "请选择本票未撤销且由铁路作业管理的运输段。",
        )
        previous = job.legs.filter(void_reason="", sequence=leg.sequence - 1).first()
        following = job.legs.filter(void_reason="", sequence=leg.sequence + 1).first()
        ensure(
            (not previous or r.ready >= previous.arrive_at)
            and (not following or r.deadline <= following.depart_at),
            "铁路时间窗与相邻运输段冲突。",
        )
    else:
        ensure(
            job.mode == Mode.RAIL and not job.legs.filter(void_reason="").exists(),
            "已有分段请指定铁路段序号。",
        )
    segment = r.leg or job
    ensure(
        (r.origin.place, r.destination.place) == (segment.origin, segment.destination),
        "所选货站与承运区间不符。",
    )
    ensure(not boxed(r) or r.service in ("box", "train"), "整箱单票请按集装箱或整列订舱。")
    ensure(r.service != "box" or boxed(r), "箱运须在单票注明箱型和箱量。")
    ensure(r.service != "train" or not r.transfers, "整列直达不能申报换车次数。")
    ensure(not r.reload or r.transfers, "直达无需换装。")
    ensure(not r.pool or r.service in ("box", "part"), "当前服务按整车独占。")
    ensure(not r.restricted or r.operator_id not in r.excluded, "指定承运方被排除。")
    ensure(not {r.origin_id, r.destination_id}.intersection(r.corridor), "经由站请排除起讫站。")
    check_stations(r, scope(r))


def terms(data):
    return dict(
        ready=data["ready"],
        deadline=data["deadline"],
        transfers=data["transfers"],
        reload=data["reload"],
        excluded=[x.pk for x in c.picked(data["excluded"], "carrier")],
        restricted=data["restricted"],
        corridor=[s.pk for s in c.picked(data["corridor"], "station")],
        instructions=data["instructions"],
    )


def create(board, d):
    job = d["shipment"]
    ensure(
        job.stage in OPEN_STAGES and not job.order_batches.filter(state="reserved").exists(),
        "请在完成货物分配后、进入运输前办理。",
    )
    leg = job.legs.filter(void_reason="", sequence=d["sequence"]).first() if d["sequence"] else None
    ensure(not d["sequence"] or leg, "请核实分段序号。")
    attrs = {
        k: d[k]
        for k in (
            "shipment",
            "operator",
            "origin",
            "destination",
            "reference",
            "service",
            "pool",
            "evidence",
        )
    }
    attrs.update(terms(d))
    r = RailOrder(workspace=board.ws, leg=leg, author=board.req.member, **attrs)
    check_terms(r)
    order = board.add(RailOrder, "RO", leg=leg, author=board.req.member, **attrs)
    revise(job)
    record_event(board.req, job, "rail_order", reference=order.number, sequence=d["sequence"])
    return order


def update(board, r, d):
    old = conditions(r)
    revise(r, **terms(d))
    check_terms(r)
    record_event(board.req, r, "conditions", before=old, after=conditions(r), reason=d["evidence"])


def conditions(r):
    return dict(
        ready=r.ready.isoformat(),
        deadline=r.deadline.isoformat(),
        transfers=r.transfers,
        reload=r.reload,
        excluded=r.excluded,
        restricted=r.restricted,
        corridor=r.corridor,
        instructions=r.instructions,
    )


def balances(r, complete=False):
    for source, values in remaining(r).values():
        pieces, kg, cube = values
        ensure(min(values) >= 0, f"{source.goods} · 分配超过同段货物余量。")
        ensure(
            (pieces > 0 and kg > 0) or not any(values),
            "请核对件数、毛重及体积余量，禁止出现零件有重量或零重有件数。",
        )
        ensure(not complete or not any(values), "铁路各段委托尚未覆盖全部货物。")
    units = RailLot.objects.filter(order__in=siblings(r), reason="")
    if boxed(r) or r.shipment.equipment == "WAGON":
        ensure(units.count() <= r.shipment.quantity, "铁路分批超过计划箱量或车数。")
        if complete:
            ensure(units.count() == r.shipment.quantity, "铁路分批与计划箱量或车数不符。")


def check_box(r, box, kind, tare):
    ensure(bool(box) == boxed(r), "请选择所需的货柜，非箱业务留空。")
    if box:
        ensure(
            box.shipment_id == r.shipment_id
            and not box.returned
            and box.seal
            and tare
            and kind in ("well", "flat", "special"),
            "请核对在用货柜、封志、箱重和承运车种。",
        )
        ensure(
            not box.rail_lots.filter(reason="", order__in=siblings(r)).exists(),
            "该柜已在此铁路段分配。",
        )
    else:
        ensure(not tare and kind != "well", "非箱货物请勿填写箱重或选择井式车。")


def add_lot(board, r, d):
    check_terms(r)
    cargo = d.pop("items")
    check_box(r, d["box"], d["kind"], d["tare"])
    sources = remaining(r)
    ensure(len({x["cargo"] for x in cargo}) == len(cargo), "每批的同一货项请合并填写。")
    parts = []
    for v in cargo:
        line = v["cargo"]
        key = line.pk if line else None
        ensure(key in sources, "请选择本票货项，未拆货项请留空。")
        src, available = sources[key]
        ensure(min(subtract(available, amounts_dict(v))) >= 0, "本批超过剩余可用货物量。")
        parts.append(RailPart(workspace=board.ws, goods=src.goods, category=src.category, **v))
    cats = sorted({p.category for p in parts} | {r.shipment.category})
    ensure(not r.pool or len(cats) == 1, "混合货类请单独安排车皮。")
    ensure(r.service != "full" or not lots(r).exists(), "整车为单批单车，请按车组办理多节。")
    totals = {k: sum(getattr(p, k) for p in parts) for k in DIMS}
    lot = board.add(
        RailLot,
        order=r,
        seal=d["box"].seal if d["box"] else "",
        categories=cats,
        actor=board.req.member,
        **d,
        **totals,
    )
    for p in parts:
        p.lot = lot
    RailPart.objects.bulk_create(parts)
    balances(r)
    record_event(board.req, lot, "reserve", lot.mark, order=r.number, **totals)


def amounts_dict(v):
    return tuple(v[k] for k in DIMS)


def suggest(board, r, d):
    items = []
    rows = []
    for i, (src, values) in remaining(r).items():
        if values[0]:
            amount = dict(zip(DIMS, [values[0], num(values[1]), num(values[2])], strict=True))
            items.append(dict(cargo=i, packing=getattr(src, "package_type", ""), **amount))
            rows.append([src.goods, *amount.values()])
    ensure(items, "本段已用完可分配数量。")
    ensure(len(items) <= 200, "请按货项分批录入。")
    return suggestions(
        "lot",
        [
            option(
                "合并余货为一批|Pack balance into one lot",
                "核实实装件重尺，可拆减或删除未装货项。|Check actuals. Reduce or remove any unshipped quantities.",
                dict(items=items, **d),
                [
                    table(
                        "可用货项|Available items",
                        ["品名|Goods", "件数|Packages", "毛重 kg|Gross kg", "体积 m³|Volume m³"],
                        rows,
                    )
                ],
            )
        ],
        "从各货项扣除同段仍有效的分批。|Remaining amounts exclude other live lots on this segment.",
    )


def payload(r):
    rows = []
    for x in lots(r).prefetch_related("parts"):
        ensure(
            not x.box_id or (not x.box.returned and x.box.seal == x.seal), "货柜占用或封志已变。"
        )
        rows.append(
            dict(
                id=x.pk,
                mark=x.mark,
                kind=x.kind,
                box=x.box.code if x.box_id else "",
                tare=str(x.tare),
                seal=x.seal,
                parts=[
                    dict(
                        cargo=p.cargo_id,
                        goods=p.goods,
                        category=p.category,
                        packing=p.packing,
                        packages=p.packages,
                        weight=str(p.weight),
                        volume=str(p.volume),
                    )
                    for p in sorted(x.parts.all(), key=lambda a: a.pk)
                ],
            )
        )
    return dict(
        shipment=r.shipment.number,
        sequence=r.leg.sequence if r.leg_id else None,
        origin=r.origin.number,
        destination=r.destination.number,
        service=r.service,
        pool=r.pool,
        lots=rows,
        **conditions(r),
    )


def validate_booking(r):
    check_terms(r)
    balances(r)
    ensure(
        lots(r).count() >= (2 if r.service == "group" else 1), "请补齐整批货物，车组应含至少两批。"
    )
    return payload(r)


def log(board, r, action, d, content=None):
    c.chronological(d["at"], r.last_at)
    board.add(
        RailMessage,
        order=r,
        actor=board.req.member,
        revision=r.revision,
        action=action,
        content=content or {},
        **d,
    )


def submit(board, r, d):
    ensure(r.shipment.stage in OPEN_STAGES, "单票已进入执行。")
    content = validate_booking(r)
    r.revision += 1
    log(board, r, "submit", d, content)
    revise(r, state="sent", last_at=d["at"])
    request_action(
        board.req,
        route(c.BOOKINGS, r.pk),
        "rail-reply",
        r.number + " · 核对铁路订舱回复",
        shipment=r.shipment,
        urgent=False,
    )


def reply(board, r, d):
    action = d.pop("decision")
    if action == "confirm":
        current = validate_booking(r)
        previous = r.messages.get(revision=r.revision, action="submit").content
        ensure(canonical_digest(previous) == canonical_digest(current), "交运清单已变化。")
    log(board, r, action, d)
    revise(
        r,
        state="confirmed" if action == "confirm" else "draft",
        last_at=d["at"],
        confirmed_at=d["at"] if action == "confirm" else None,
        booking=d["reference"] if action == "confirm" else "",
    )
    resolve_action(board.req, route(c.BOOKINGS, r.pk), "rail-reply", d["evidence"])


def request_change(board, r, d):
    ensure(r.shipment.stage in OPEN_STAGES, "请在进入运输执行前改订。")
    action = d.pop("request")
    log(board, r, action, d)
    revise(r, state="changing" if action == "amend" else "cancelling", last_at=d["at"])
    request_action(
        board.req,
        route(c.BOOKINGS, r.pk),
        "rail-change",
        r.number + " · 核实改订或取消回执",
        shipment=r.shipment,
    )


def response(board, r, d):
    new = r.state == "changing"
    release = d.pop("decision") == "release"
    action = ("changed" if new else "cancelled") if release else "refuse"
    log(board, r, action, d)
    revise(
        r,
        state=("draft" if new else "void") if release else "confirmed",
        last_at=d["at"],
        confirmed_at=None if release else r.confirmed_at,
        booking="" if new and release else r.booking,
        reason=d["evidence"] if release and not new else "",
    )
    resolve_action(board.req, route(c.BOOKINGS, r.pk), "rail-change", d["evidence"])

# SPDX-FileCopyrightText: 2026 yangbobo2021
from collections import Counter
from decimal import Decimal
from math import prod

from django.utils import timezone

from ..access import next_number, record_event, revise
from ..boards.freight import ensure, rounded
from ..dossiers.common import chronological
from ..freight import verify_cargo
from ..models import Stage
from ..movement import REVIEWED
from ..warehouse import common as c
from ..warehouse import ledger
from ..workflow import trigger
from . import packing
from . import service as f
from .models import CartonLine, CaseScan, Fulfilment


def measures(boxes):
    actual = sum((x.actual or Decimal(0)) for x in boxes)
    volume = sum(Decimal(prod(x.box.outer)) / Decimal(10**9) for x in boxes)
    return dict(packages=len(boxes), weight=actual, volume=rounded(volume))


def verify_order(r, boxes, expected, at):
    f.check_order(r)
    ensure(
        boxes
        and all(x.state == expected and x.actual and x.seal and x.last_at <= at for x in boxes),
        "请核对逐箱实绩、封识与时间。",
    )
    amounts = Counter()
    special = False
    for box in boxes:
        packing.verify(box, at)
    for x in CartonLine.objects.filter(carton__in=boxes).select_related("scan__step__claim"):
        amounts[x.scan.step.claim.demand_id] += x.packed
    for demand in f.demands(r):
        ensure(amounts[demand.pk] == demand.quantity, "实际出货量与指令不符。")
        if demand.quantity and demand.product.category in REVIEWED:
            special = True
    if r.shipment:
        ensure(r.shipment.stage in (Stage.DRAFT, Stage.BOOKED), "单票状态不符。")
        totals = measures(boxes)
        ensure(
            all(getattr(r.shipment, k) == v for k, v in totals.items()),
            "请先按箱数、实重和外尺寸体积更新关联单票。",
        )
        verify_cargo(r.shipment)
    return special


def create_job(board, r, d):
    from ..transport import ShipmentSerializer

    f.check_order(r)
    rows = [x.product for x in f.demands(r) if x.quantity]
    ensure(len(set(p.category for p in rows)) == 1, "混合货类需按实际货物分别安排运输。")
    totals = measures(list(packing.boxes(r)))
    serializer = ShipmentSerializer(
        data=dict(
            customer=r.contract.owner_id,
            origin=r.contract.warehouse.place,
            destination=r.destination,
            reference=r.reference,
            category=rows[0].category,
            goods=", ".join(dict.fromkeys(p.name for p in rows))[:200],
            shipper=r.contract.owner.name[:180],
            consignee=r.recipient[:180],
            owner=board.req.member.pk,
            **{k: d[k] for k in ("mode", "direction", "equipment", "quantity")},
            **totals,
        ),
        context={"request": board.req},
    )
    serializer.is_valid(raise_exception=True)
    job = serializer.save(workspace=board.ws, number=next_number(board.ws, "S"))
    trigger(board.req, job, timezone.localdate())
    revise(r, shipment=job)
    record_event(board.req, job, "from_warehouse", outbound=r.number, evidence=d["evidence"])
    f.tasks(board.req, r)


def review(board, r, d):
    boxes = list(packing.boxes(r))
    member = board.req.member
    at = d["at"]
    prior = (
        r.shipping.filter(action__in=("revoke", "reject"))
        .order_by("-at")
        .values_list("at", flat=True)
        .first()
    )
    chronological(at, prior)
    ensure(all(x.last_at <= at for x in boxes), "复核时间早于集货。")
    ensure(
        not CaseScan.objects.filter(line__carton__in=boxes, actor=member, voided=None).exists()
        and not any(x.sealed_by_id == member.pk for x in boxes),
        "请由未参与本次实装和封箱的主管独立复核。",
    )
    approve = d["decision"] == "approve"
    if approve:
        special = verify_order(r, boxes, "staged", at)
        ensure(not special or d["special"], "特殊货物须提供专项复核记录。")
        ensure(
            d["vehicle"]
            and d["packages"] == len(boxes)
            and d["weight"] == measures(boxes)["weight"],
            "请复核运输标识、箱数和实重。",
        )
    revise(
        r,
        reviewer=member if approve else None,
        review=d["evidence"],
        checked_at=at if approve else None,
        special=d["special"],
        vehicle=d["vehicle"] if approve else "",
        state="ready" if approve else "packed",
    )
    packing.track(board.req, r, d["decision"], at, d["evidence"], d["vehicle"])
    f.tasks(board.req, r)


def revoke(board, r, d):
    from ..road.cartage import guard_outbound

    guard_outbound(r)
    ensure(not packing.boxes(r).filter(state="loaded").exists(), "请先逐箱撤载。")
    chronological(d["at"], max([r.checked_at, *packing.boxes(r).values_list("last_at", flat=True)]))
    packing.track(board.req, r, "revoke", d["at"], d["evidence"], r.vehicle)
    revise(r, state="review", reviewer=None, review="", special="", checked_at=None, vehicle="")
    f.tasks(board.req, r)


def load(board, box, d, undo=False):
    r = box.order
    packing.start(box, d, undo=undo)
    ensure(
        r.state == "ready"
        and r.vehicle == d["vehicle"]
        and box.seal == d["seal"]
        and box.staged.code == d["source"],
        "请核对放行记录、承运标识、待发位和封识。",
    )
    chronological(d["at"], r.checked_at)
    if not undo:
        packing.verify(box, d["at"])
    packing.update(
        board,
        box,
        "unload" if undo else "load",
        d,
        ref=r.vehicle,
        state="staged" if undo else "loaded",
    )


def dispatch(board, r, d):
    at = d["at"]
    chronological(at, max(r.checked_at, r.release_after))
    c.applicable(r.contract, at)
    ensure(d["vehicle"] == r.vehicle and r.reviewer_id, "请核对复核人与运输标识。")
    boxes = list(packing.boxes(r))
    special = verify_order(r, boxes, "loaded", at)
    ensure(not special or r.special, "请补充专项复核记录。")
    ensure(
        not Fulfilment.objects.filter(
            workspace=r.workspace, carrier=r.carrier, handover=d["handover"]
        ).exists(),
        "承运交接号已登记。",
    )
    event = ledger.begin(board, r.contract, "ship", at, d["evidence"], f.OUT, r)
    for box in boxes:
        quantities = Counter()
        for line in packing.contents(box):
            quantities[line.position_id] += line.packed
        for position, n in quantities.items():
            ledger.withdraw(board, event, position, n)
        revise(box, state="sent", last_at=at)
        record_event(board.req, box, "dispatched", shipment=r.shipment_id, reference=d["handover"])
    for claim in f.claims(r).filter(state="picked"):
        revise(claim, state="sent")
    revise(r, state="sent", handover=d["handover"], dispatch_event=event, dispatched_at=at)
    packing.track(board.req, r, "ship", at, d["evidence"], r.handover, event=event)
    f.sync(board.req, r)


def deliver(req, r, day, signer, evidence, job=None):
    from ..road.cartage import guard_outbound

    guard_outbound(r, delivery=True)
    ensure(
        r.state == "sent" and r.shipment_id == getattr(job, "pk", None),
        "交付来源不符，关联单票须按实际节点签收。",
    )
    if not job:
        ensure(
            c.today(r.contract.warehouse, r.dispatched_at) <= day <= c.today(r.contract.warehouse),
            "签收日不得早于发货或晚于当前业务日。",
        )
    revise(r, state="delivered", delivered_on=day, recipient_signer=signer, closure=evidence)
    packing.track(req, r, "deliver", timezone.now(), evidence, signer)
    f.sync(req, r)


def milestone(req, job, target, day, evidence):
    if target == Stage.DELIVERED:
        r = job.releases.filter(state="sent").first()
        if r:
            deliver(req, r, day, job.number, evidence, job)

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Maintain expected, received, accepted and stowed as separate measures."""

from decimal import Decimal

from django.utils import timezone

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..controls.service import guard as trade_guard
from ..dossiers.common import chronological
from ..entries.guards import guard as release_guard
from ..models import Stage
from ..movement import reached
from ..supply.catalog import check_units
from ..supply.models import Allocation
from ..transit.process import guard as transit_guard
from . import common as c
from . import ledger
from .models import GoodsReceipt, InboundNotice, NoticeLine

NOTICES = "inbound"
RECEIPTS = "goods-receipts"
OPEN = ("expected", "arrived", "review")
FLAGS = {
    "short": "短少|Short",
    "over": "溢收|Over",
    "batch": "批号不符|Batch mismatch",
    "late": "超窗|Late",
    "damage": "残损|Damaged",
    "thermal": "温度异常|Temperature excursion",
    "expired": "过期|Expired",
    "rejected": "质检拒收|Rejected",
}


def lines(r):
    return r.items.select_related("product", "allocation__line__order").prefetch_related("receipts")


def remaining(allocation):
    scheduled = sum(
        (line.received if line.notice.state == "closed" else max(line.received, line.quantity))
        for line in allocation.asns.exclude(notice__state="void").select_related("notice")
    )
    return max(Decimal(0), allocation.actual - scheduled)


def allocations(job):
    return Allocation.objects.filter(
        dispatch__shipment=job, dispatch__state__in=("loaded", "delivered"), actual__gt=0
    ).select_related("line__product", "line__order", "dispatch")


def discrepancies(r):
    flags = set()
    for x in lines(r):
        if x.received < x.quantity:
            flags.add("short")
        for intake in x.receipts.all():
            flags.update(intake.flags)
            if intake.rejected:
                flags.add("rejected")
    if r.arrived and r.arrived > r.until:
        flags.add("late")
    return sorted(flags)


def has_job(cn, job):
    if job:
        ensure(
            job.stage not in (Stage.CANCELLED, Stage.CLOSED) and job.customer_id == cn.owner_id,
            "请核对单票、合同货主和业务状态。",
        )
        ensure(job.destination == cn.warehouse.place, "到仓单票与仓库地点不一致。")


def guard_job(job, attrs):
    if job and any(
        k in attrs and attrs[k] != getattr(job, k)
        for k in ("customer", "destination", "direction", "mode")
    ):
        ensure(
            not job.notices_in.exclude(state="void").exists(), "已有到仓预报，请先核对库存业务。"
        )


def guard_step(job, target):
    if target == Stage.CANCELLED:
        ensure(
            not job.notices_in.exclude(state="void").exists(), "单票已有到仓依据，请先核对预报。"
        )
    if target == Stage.CLOSED:
        ensure(not job.notices_in.filter(state__in=OPEN).exists(), "到仓预报尚未核对完毕。")


def tasks(board, r, receipt=None):
    path = route(NOTICES, r.pk)
    resolve_action(board.req, path, "warehouse-in", r.state)
    if r.state in OPEN:
        name = {"expected": "核对到仓预报", "arrived": "核对实收及上架", "review": "复核到仓差异"}[
            r.state
        ]
        request_action(
            board.req,
            path,
            "warehouse-in",
            r.number + " · " + name,
            shipment=r.shipment,
            due=timezone.localdate(r.until),
            urgent=r.state == "review",
        )
    if receipt:
        work = route(RECEIPTS, receipt.pk)
        resolve_action(board.req, work, "warehouse-qa", receipt.state)
        if receipt.state in ("pending", "stow"):
            action = "到货质检" if receipt.state == "pending" else "待上架"
            request_action(
                board.req,
                work,
                "warehouse-qa",
                receipt.number + " · " + action,
                shipment=r.shipment,
                urgent=bool(receipt.flags),
            )


def create(board, d):
    contract = d["contract"]
    job = d["shipment"]
    ensure(d["expected"] <= d["until"], "到仓窗口有误。")
    c.applicable(contract, d["expected"])
    c.applicable(contract, d["until"])
    has_job(contract, job)
    items = d.pop("items")
    required = job and job.order_batches.exclude(state="void").exists()
    ensure(len({x["line"] for x in items}) == len(items), "预报行号重复。")
    r = board.add(InboundNotice, "ASN", author=board.req.member, state="expected", **d)
    for row in items:
        p = row["product"]
        ensure(p.owner_id == contract.owner_id, "商品不属于合同货主。")
        check_units(p, row["quantity"])
        a = row["allocation"]
        if required or a:
            ensure(
                a
                and job
                and a.dispatch.shipment_id == job.pk
                and a.line.product_id == p.pk
                and a.dispatch.state in ("loaded", "delivered"),
                "请对应订单发运批次的实装行。",
            )
            ensure(row["quantity"] <= remaining(a), "本行预报超出实装余量。")
        board.add(NoticeLine, notice=r, **row)
    tasks(board, r)
    return r


def arrive(board, r, d):
    chronological(d["at"])
    has_job(r.contract, r.shipment)
    c.applicable(r.contract, d["at"])
    if r.shipment_id:
        ensure(reached(r.shipment, Stage.ARRIVED), "关联单票需要先核实到港节点。")
        ensure(
            not r.shipment.milestones.filter(
                stage=Stage.ARRIVED, occurred_on__gt=timezone.localdate(d["at"])
            ).exists(),
            "到仓早于抵达记录。",
        )
    revise(
        r,
        state="arrived",
        arrived=d["at"],
        vehicle=d["vehicle"],
        arrival=d["evidence"],
        last_at=d["at"],
    )
    tasks(board, r)


def verify_source(r, p, at, bond):
    if not r.shipment_id:
        return
    job = r.shipment
    has_job(r.contract, job)
    trade_guard(job, day=timezone.localdate(at))
    if bond:
        ensure(bond.cargo.shipment_id == job.pk, "监管批次与到仓单票不同。")
        transit_guard(job, "release", at)
    else:
        ensure(
            not job.cargo_lines.filter(bond_lots__product=p, bond_lots__state="active").exists(),
            "对应货项已入区，请关联监管批次。",
        )
        release_guard(job, at=at)
        if job.direction == "import":
            ensure(
                reached(job, Stage.CLEARED)
                and not job.milestones.filter(
                    stage=Stage.CLEARED, occurred_on__gt=timezone.localdate(at)
                ).exists(),
                "进口单票须核对进口放行或指定监管批次。",
            )


def receive(board, r, d, *, transfer=None):
    if hasattr(r, "transfer"):
        ensure(
            transfer and transfer.pk == r.transfer.pk and d["line"].notice_id == r.pk,
            "调入预报请按在途行收货。",
        )
    line = d["line"]
    p = line.product
    quantity = d["quantity"]
    at = d["at"]
    chronological(at, r.last_at)
    verify_source(r, p, at, d["bond"])
    from .identifiers import verify_item

    if not transfer:
        verify_item(p, d["scan"], d, plate=d["plate"])
    ensure(line.received + quantity < ledger.LIMIT, "数量超限。")
    flags = []
    if line.received + quantity > line.quantity:
        flags.append("over")
    if d["damaged"]:
        flags.append("damage")
    if line.batch and d["batch"] != line.batch:
        flags.append("batch")
    if p.temperature_min is not None:
        ensure(d["temperature"] is not None, "温控商品须记录实测温度。")
        if not p.temperature_min <= d["temperature"] <= p.temperature_max:
            flags.append("thermal")
    if d["expiry"] and d["expiry"] < c.today(r.contract.warehouse, at):
        flags.append("expired")
    ensure(not flags or d["variance"], "到货有差异，请记录原因和现场依据。")
    pending = r.contract.inspect or bool(flags)
    kind = "damage" if d["damaged"] else ("qa" if pending else "free")
    event = ledger.begin(board, r.contract, "receive", at, d["evidence"], NOTICES, r)
    pos = ledger.accept(
        board,
        event,
        r.contract,
        p,
        d["bin"],
        quantity,
        d,
        condition=kind,
        plate=d["plate"],
        bond=d["bond"],
        transfer=transfer,
    )
    row = board.add(
        GoodsReceipt,
        "GR",
        line=line,
        lot=pos.lot,
        position=pos,
        flags=flags,
        receiver=board.req.member,
        state="pending" if pending else "stow",
        accepted=Decimal(0) if pending else quantity,
        **{
            k: d[k]
            for k in ("quantity", "scan", "temperature", "variance", "at", "reference", "evidence")
        },
    )
    revise(line, received=line.received + quantity)
    revise(r, last_at=at)
    record_event(board.req, row, "goods_in", source=r.number, receipt=row.reference, flags=flags)
    tasks(board, r, row)
    return RECEIPTS, row


def inspect(board, r, d):
    approved = d["accepted"]
    src = r.position
    contract = r.lot.contract
    p = r.lot.product
    if r.flags:
        ensure(r.receiver_id != board.req.member.pk, "异常货物请由另一位有权人员核验。")
    ensure(approved <= r.quantity, "接收数量超出实收。")
    check_units(p, approved)
    extra = r.quantity - approved
    reject_bin = d["reject_bin"]
    ensure(bool(extra) == bool(reject_bin), "拒收须提供隔离位，全部接收时留空。")
    if approved:
        ensure(
            not r.lot.expiry or r.lot.expiry >= c.today(contract.warehouse, d["at"]),
            "已过期不能作为合格品。",
        )
        if r.lot.bond_id:
            ensure(not r.lot.bond.hold, "监管差异未解除。")
    event = ledger.begin(board, contract, "inspect", d["at"], d["evidence"], RECEIPTS, r)
    # Separate plates when splitting a rejected remainder from the original handling unit.
    if extra:
        ledger.relocate(
            board,
            event,
            src,
            reject_bin,
            extra,
            condition="hold",
            plate=d["reject_plate"] or ("" if approved else src.plate),
        )
    dest = (
        ledger.relocate(board, event, src, src.bin, approved, condition="free")
        if approved
        else None
    )
    revise(
        r,
        state="stow" if approved else "done",
        accepted=approved,
        rejected=extra,
        inspector=board.req.member,
        inspected=d["at"],
        result=d["evidence"],
        position=dest,
    )
    revise(r.line.notice)
    tasks(board, r.line.notice, r)


def finish(board, r, d):
    ensure(not hasattr(r, "transfer") or r.transfer.state == "done", "请先核对全部在途库存。")
    ensure(r.items.filter(received__gt=0).exists(), "无实收记录，若未到货请核实撤回。")
    ensure(
        not GoodsReceipt.objects.filter(line__notice=r).exclude(state="done").exists(),
        "请先完成质检、隔离和上架。",
    )
    issues = discrepancies(r)
    revise(
        r,
        state="review" if issues else "closed",
        close_reason=d["evidence"],
        closer=board.req.member,
    )
    tasks(board, r)


def review(board, r, d):
    ensure(
        r.closer_id != board.req.member.pk
        and not GoodsReceipt.objects.filter(line__notice=r, receiver=board.req.member).exists(),
        "请由未参与收货和结案的人复核。",
    )
    revise(
        r,
        state="closed" if d["decision"] == "accept" else "arrived",
        decision=d["evidence"],
        reviewer=board.req.member,
    )
    tasks(board, r)

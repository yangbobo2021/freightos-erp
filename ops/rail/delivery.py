# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Piece-level acceptance, refusal, return and customer-directed recovery."""

from dataclasses import dataclass

from django.db.models import Q
from django.utils import timezone

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..controls.service import guard as screen
from ..models import Stage
from ..movement import Direction, reached
from ..road import proofs
from ..transit.process import guard as transit
from . import common as c
from . import orders, receiving
from .models import RailDelivery, RailReceiptLine

SLUG = "rail-deliveries"
CHANNELS = {
    "portal": "门户|Portal",
    "mail": "邮件|Email",
    "edi": "电子交换|EDI",
    "call": "电话|Call",
    "other": "其他|Other",
}
ACTIONS = {
    "notice": "到货通知|Arrival notice",
    "take": "领取|Collected",
    "refuse": "拒收暂存|Refused and held",
    "restore": "同意再提|Ready for recollection",
    "return": "授权交回|Authorised return",
    "settle": "差异结清|Reconciled",
}
META = ("at", "reference", "counterparty", "evidence", "place", "authority")


@dataclass(frozen=True)
class Qty:
    total: int = 0
    damaged: int = 0

    def __add__(self, other):
        return Qty(self.total + other.total, self.damaged + other.damaged)

    def __sub__(self, other):
        value = Qty(self.total - other.total, self.damaged - other.damaged)
        ensure(0 <= value.damaged <= value.total, "总件数、完好或破损件数超过对应余量。")
        return value


@dataclass
class Balance:
    lot: object
    observed: Qty
    available: Qty
    held: Qty = Qty()
    collected: Qty = Qty()
    returned: Qty = Qty()

    def apply(self, kind, amount):
        if kind in ("take", "refuse"):
            self.available -= amount
            if kind == "take":
                self.collected += amount
            else:
                self.held += amount
        elif kind in ("restore", "return"):
            self.held -= amount
            if kind == "restore":
                self.available += amount
            else:
                self.returned += amount


def balances(order, incident=None):
    incident = incident or receiving.applied(order)
    actual = (
        {x.lot_id: Qty(x.packages, x.damaged) for x in incident.observations.all()}
        if incident
        else {}
    )
    rows = {}
    for lot in orders.lots(order):
        observed = actual.get(lot.pk, Qty(lot.packages))
        rows[lot.pk] = Balance(
            lot, observed, Qty(min(observed.total, lot.packages), observed.damaged)
        )
    for k, kind, n, bad in (
        RailReceiptLine.objects.filter(receipt__order=order)
        .order_by("receipt_id")
        .values_list("lot_id", "receipt__kind", "packages", "damaged")
    ):
        rows[k].apply(kind, Qty(n, bad))
    return rows


def pending(row):
    return row.held.total + row.available.total


def delivery_day(r, at):
    job = r.shipment
    last = not r.leg_id or not job.legs.filter(sequence__gt=r.leg.sequence, void_reason="").exists()
    if last:
        required = {
            Direction.IMPORT: Stage.CLEARED,
            Direction.TRANSIT: Stage.RELEASED,
            Direction.CROSS: Stage.RELEASED,
        }.get(job.direction, Stage.ARRIVED)
        ensure(reached(job, required), "请先完成单票到达及适用的放行手续。")
        transit(job, "release", at)
    else:
        ensure(reached(job, Stage.DEPARTED), "请先核实联运在途状态。")
    day = timezone.localdate(at)
    ensure(not job.milestones.filter(occurred_on__gt=day).exists(), "提货日期早于单票已登记实绩。")
    screen(job, day=day)


def new(board, r, kind, d, **extras):
    c.chronological(d["at"], r.last_at)
    receipt = board.add(
        RailDelivery,
        "RD",
        actor=board.req.member,
        order=r,
        kind=kind,
        **{k: d[k] for k in META},
        **extras,
    )
    record_event(board.req, receipt, kind, order=r.number, reference=receipt.reference)
    return receipt


def notify(board, r, d):
    receipt = new(board, r, "notice", d, channel=d["channel"])
    revise(r, last_at=receipt.at)


def finish(board, r, receipt):
    revise(r, state="done", last_at=receipt.at)
    for source in ("rail-pickup", "rail-refusal", "rail-settle"):
        resolve_action(board.req, route(c.BOOKINGS, r.pk), source, receipt.evidence)


def proof(board, d):
    docs = proofs.capture(d)
    match = Q()
    for k in ("photo_hash", "signed_hash"):
        if docs[k]:
            match |= Q(**{k: docs[k]})
    if match:
        ensure(
            not RailDelivery.objects.filter(match, workspace=board.ws).exists(),
            "该签名或影像已用于其他提货回执，请核实。",
        )
    return docs


def distribute(board, r, kind, d):
    ensure(r.receipts.filter(kind="notice").exists(), "请先登记实际到货通知。")
    delivery_day(r, d["at"])
    incident = receiving.applied(r)
    rows = balances(r, incident)
    docs = proof(board, d) if kind in ("take", "refuse") else {}
    receipt = new(board, r, kind, d, **docs)
    c.picked(d["lines"], "lot")
    for line in d["lines"]:
        lot = line["lot"]
        ensure(lot.pk in rows, "请选择本委托的有效批次。")
        amount = Qty(line["packages"], line["damaged"])
        ensure(0 <= amount.damaged <= amount.total, "破损件数超过本次点交。")
        if kind in ("restore", "return"):
            ensure(
                not lot.distributions.filter(
                    receipt__kind="refuse", receipt__actor=board.req.member
                ).exists(),
                "请由未登记该批拒收的主管核准。",
            )
        rows[lot.pk].apply(kind, amount)
        board.add(RailReceiptLine, receipt=receipt, **line)
    path = route(c.BOOKINGS, r.pk)
    if any(row.held.total for row in rows.values()):
        request_action(
            board.req, path, "rail-refusal", r.number + " · 核实铁路拒收与暂存", shipment=r.shipment
        )
    else:
        resolve_action(board.req, path, "rail-refusal", d["evidence"])
    if not any(pending(row) for row in rows.values()):
        if not incident and not any(row.returned.total for row in rows.values()):
            finish(board, r, receipt)
            return
        request_action(
            board.req,
            path,
            "rail-settle",
            r.number + " · 复核实收差异及处理凭据",
            shipment=r.shipment,
        )
    revise(r, last_at=receipt.at)


def settle(board, r, d):
    delivery_day(r, d["at"])
    ensure(r.receipts.filter(kind="notice").exists(), "请先核对到货通知。")
    incident = receiving.applied(r)
    rows = balances(r, incident)
    ensure(not any(pending(row) for row in rows.values()), "请先处理待提或拒收余量。")
    ensure(incident or any(row.returned.total for row in rows.values()), "没有待处理差异。")
    ensure(
        not incident or incident.author_id != board.req.member.pk, "请由未登记实收差异的主管复核。"
    )
    finish(board, r, new(board, r, "settle", d))


def require_receipts(orders, day):
    for r in orders:
        totals = balances(r)
        ensure(
            sum(v.collected.total for v in totals.values())
            and not any(v.returned.total for v in totals.values()),
            "铁路委托仍有交回货物或无实际签收，请核对交付结果。",
        )
        ensure(not day or timezone.localdate(r.last_at) <= day, "单票交付日期早于实收处理。")

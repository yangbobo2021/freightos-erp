# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Forwarder custody using an external handler's acceptance, separate from local packing."""

from django.utils import timezone

from ..access import record_event, revise
from ..boards.base import label, stamp, table
from ..boards.forms import instant, lines, proof, text
from ..localization import message as localized
from .common import FIELDS, Amount, demand
from .models import GroundReceipt
from .planner import log_event
from .units import open_loads, selection


def fields(hop):
    return [
        text("agent", "地勤或货站|Handling agent", 180),
        instant("at", "实际收运|Accepted at"),
        proof("收运回执|Handler receipt"),
        lines(
            "tallies",
            "逐单核对回执|Check against the receipt",
            [selection(hop), *FIELDS],
            hi=300,
            default=[
                {"load": key, **Amount.of(row).payload()} for key, row in open_loads(hop).items()
            ],
            hint="已带入本次订舱量，逐行核对原始回执。实收不符时先登记短装或改配。|Expected amounts shown. Resolve any discrepancies before accepting.",
        ),
    ]


def reconcile(loads, rows):
    pending = dict(loads)
    result = []
    for row in rows:
        load = pending.pop(row["load"], None)
        demand(load, "请按本航段的运单逐行核对，每票限一行。")
        expected = Amount.of(load)
        demand(
            Amount.of(row) == expected,
            localized("{0} 实收件重体积不符，请核对回执或登记短装。", load.house.label),
        )
        result.append({"load": str(load.pk), "house": load.house.label, **expected.payload()})
    demand(not pending, "地勤回执尚未覆盖本航段全部运单。")
    return result


def current(hop):
    return hop.ground_receipts.filter(withdrawn=None).first()


def check(hop):
    receipt = current(hop)
    if not receipt:
        return False
    demand(
        not hop.packing.filter(active=True).exists()
        and receipt.accepted == hop.accepted
        and receipt.reference == hop.acceptance,
        "本段交接与地勤回执不一致，请核实收运。",
    )
    rows = [{**r, **Amount.from_payload(r).data()} for r in receipt.tallies]
    demand(reconcile(open_loads(hop), rows) == receipt.tallies, "运单与地勤交接信息不一致。")
    return True


def record(board, hop, data):
    reference = data["evidence"]
    receipt = board.add(
        GroundReceipt,
        hop=hop,
        agent=data["agent"],
        reference=reference,
        accepted=data["at"],
        tallies=reconcile(open_loads(hop), data["tallies"]),
    )
    record_event(
        board.req,
        receipt,
        "ground_accept",
        hop.booking.number,
        flight=hop.flight.code,
        agent=receipt.agent,
        reference=reference,
        accepted=receipt.accepted,
        tallies=receipt.tallies,
    )
    log_event(board.req, hop.booking, "station", reference)


def withdraw(board, hop, reason):
    receipt = current(hop)
    demand(receipt and hop.state == "accepted" and not hop.depart, "仅可撤回尚未起飞的地勤回执。")
    revise(receipt, withdrawn=timezone.now(), reversal=reason)
    revise(hop, state="planned", accepted=None, acceptance="")
    record_event(
        board.req,
        receipt,
        "ground_withdraw",
        hop.booking.number,
        evidence=reason,
        reference=receipt.reference,
    )
    log_event(board.req, hop.booking, "withdraw", reason)


def section(order):
    receipts = list(
        GroundReceipt.objects.filter(hop__booking=order)
        .select_related("hop__flight")
        .order_by("id")
    )
    if not receipts:
        return None
    return table(
        "外包地勤交接|Handler receipts",
        [
            "航班|Flight",
            "地勤或货站|Handler",
            "实收|Accepted",
            "回执|Receipt",
            "运单|Waybill",
            "件重体积|Freight",
            "状态|State",
            "撤销凭据|Reversal",
        ],
        [
            [
                receipt.hop.flight.code,
                receipt.agent,
                stamp(receipt.accepted),
                receipt.reference,
                row["house"],
                Amount.from_payload(row).show(),
                label("已撤销|Withdrawn", "muted") if receipt.withdrawn else label("有效|Current"),
                receipt.reversal,
            ]
            for receipt in receipts
            for row in receipt.tallies
        ],
    )

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Document a carrier's terminal short-landing response without booking a fictitious recovery."""

from datetime import datetime

from django.utils import timezone

from ..access import LEADS, OPERATIONS, record_event, revise
from ..boards.base import Board, command, note
from ..boards.forms import choice, count, instant, proof
from ..carriage import outturn
from .common import complete, demand

ACTIONS = {
    "propose": "提交未补回|Reported shortfall",
    "return": "退回|Returned",
    "withdraw": "撤回|Withdrawn",
    "approve": "核准未补回|Confirmed shortfall",
}
DECISIONS = {"approve": "核准|Confirm shortfall", "return": "退回|Return"}


def pending(r):
    return bool(r.state == "open" and r.history and r.history[-1].get("action") == "propose")


def outstanding(r):
    return r.pieces - r.recovered if r.state == "open" else 0


def lost(r):
    return r.pieces - r.recovered if r.state == "claim" else 0


def final(r):
    h = r.hop
    return (
        r.kind == "short"
        and r.state == "open"
        and not pending(r)
        and h.active
        and h.state == "arrived"
        and h.flight.destination == r.house.shipment.destination
        and not h.booking.hops.filter(active=True, sequence__gt=h.sequence).exists()
    )


def check_time(r, at):
    checkpoint = datetime.fromisoformat(r.history[-1]["at"]) if r.history else r.occurred
    demand(checkpoint <= at <= timezone.now(), "处理时间应在事件和前次处理之后且不晚于当前。")


def notices(r):
    if pending(r):
        return [
            note(
                "未补回记录等待另一位主管复核。补到货物时，先退回或撤回该记录。|Awaiting independent review. Return or withdraw the proposal before recording a recovery.",
                "warning",
            )
        ]
    if r.state == "claim":
        return outturn.notices(r.house.shipment) or [
            note(
                "请核对末段交接，到货拆单后按分单核实交付件数。|Reconcile the final sector. Check the delivery quantity by house after breakdown.",
                "warning",
                f"/work/air-files/{r.house.file_id}",
            )
        ]
    return []


def save(board, r, d, action):
    check_time(r, d["at"])
    req = board.req
    n = outstanding(r)
    entry = dict(
        at=d["at"].isoformat(),
        action=action,
        actor=req.user.username,
        member=req.member.pk,
        pieces=n,
        evidence=d["evidence"],
        reply=d.get("reply", ""),
    )
    approved = action == "approve"
    revise(
        r,
        history=[*r.history, entry],
        state="claim" if approved else "open",
        resolution=d["evidence"] if approved else "",
    )
    if approved:
        complete(req, r.task, d["evidence"])
    else:
        title = "复核空运未补回" if pending(r) else "处理空运少到"
        revise(
            r.task,
            owner=None if pending(r) else req.member,
            title=f"{title} · {r.house.label}"[:150],
        )
    revise(r.hop.booking)
    revise(r.house.file)
    revise(r.house.shipment)
    record_event(
        req,
        r.house.shipment,
        "air_shortfall",
        case=r.number,
        decision=action,
        reported=r.pieces,
        recovered=r.recovered,
        balance=n,
    )


class Shortages(Board):
    def claim_fields(self, r):
        n = outstanding(r)
        return [
            count("pieces", "核实未补回件数|Confirmed missing pieces", n, n),
            instant("at", "航司终局回执时间|Final response time"),
            proof("航司终局回执|Final carrier response", "reply"),
            proof("追查与索赔交接依据|Tracing and claim handover"),
        ]

    @command(
        "claim",
        "核对未补回|Verify unrecovered pieces",
        "claim_fields",
        roles=OPERATIONS,
        when=final,
        help="仅用于目的站结束追查且未补回的余数。实际补到须先单独登记。|Use for the final station after tracing ends. Record all actual recoveries first.",
    )
    def submit_shortfall(self, r, d):
        save(self, r, d, "propose")

    @command(
        "withdraw-claim",
        "撤回未补回记录|Withdraw shortfall",
        [instant("at", "撤回时间|Withdrawal time"), proof("撤回依据|Reason")],
        roles=OPERATIONS,
        when=pending,
    )
    def withdraw_shortfall(self, r, d):
        demand(r.history[-1]["member"] == self.req.member.pk, "请由原经办人撤回未补回记录。")
        save(self, r, d, "withdraw")

    @command(
        "review-claim",
        "复核未补回|Review shortfall",
        [
            choice("decision", "核对结果|Decision", DECISIONS),
            instant("at", "核对时间|Review time"),
            proof("核对凭据|Review evidence"),
        ],
        roles=LEADS,
        when=pending,
        style="primary",
        help="核准后保留短少记录。到货拆单后仍须按客户同意的范围办理交付。|Confirmation keeps the shortage on record. Delivery still requires customer authority after breakdown.",
    )
    def review_shortfall(self, r, d):
        demand(r.history[-1]["member"] != self.req.member.pk, "请由另一位主管核准未补回记录。")
        save(self, r, d, d["decision"])

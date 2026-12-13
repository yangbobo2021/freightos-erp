# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read physical scale tickets as evidence. Corrections append another observation."""

from ..access import record_event, revise
from ..boards.freight import ensure
from . import field as f
from .models import YardTicket

STATUS = {
    "clear": "一致|Matched",
    "held": "须复磅|Reweigh required",
    "review": "待复核|Review",
    "accepted": "差异获准|Accepted",
    "returned": "退回重称|Reweigh requested",
}
DECISIONS = {"accept": "差异获准|Accept variance", "return": "要求重新称量|Return for reweighing"}


def prior(r):
    return (
        YardTicket.objects.filter(
            use__visit=r, use__span__phase="weigh_in", use__completed__isnull=False
        )
        .order_by("-pk")
        .first()
    )


def read(board, r, d):
    x = f.current(r)
    ensure(f.scales(x), "请先进入预约的过磅位置。")
    ensure(
        not YardTicket.objects.filter(yard=r.yard, reference=d["reference"]).exists(),
        "场站已使用此磅单。",
    )
    w = d["gross"]
    value = delta = None
    reason = ""
    status = "clear"
    site = r.yard.site
    if x.span.phase == "weigh_out" and r.weighing == "pair":
        entry = prior(r)
        ensure(entry and entry.state in ("clear", "accepted"), "请核实入场有效磅单。")
        value = (entry.gross - w) if r.service in ("unload", "drop", "strip") else (w - entry.gross)
        delta = value - r.cargo
        if delta != 0:
            status, reason = "review", "两次差重和预约载重不一致。|Measured load differs from plan."
        if value <= 0:
            status, reason = "held", "进出称重差值与作业方向不符。|Review weight direction."
    if w > r.gross or w > x.point.gross or (site.gross and w > site.gross):
        status, reason = "held", "实重超过预约或位置上限。|Weight exceeds declared or site limits."
    e = f.stamp(board, r, "scale", d, kg=str(w), phase=x.span.phase, position=x.point.code)
    tick = board.add(
        YardTicket,
        "YW",
        yard=r.yard,
        use=x,
        event=e,
        reference=e.reference,
        gross=w,
        net=value,
        variance=delta,
        state=status,
        reason=reason,
    )
    record_event(board.req, tick, "yard_weigh", visit=r.number, state=status)
    revise(r, last_at=e.at)
    if status == "clear":
        f.resolve(board, r, f.SCALE, "复磅已核实")
    else:
        f.warn(board, r, f.SCALE, "请复核地磅记录与载重差异")


def review(board, r, d):
    x = f.current(r)
    ensure(f.scales(x), "当前未称重。")
    tick = x.tickets.select_related("event").order_by("-pk").first()
    ensure(
        tick and tick.reference == d["ticket"] and tick.state == "review",
        "请核实最新的待复核磅单。",
    )
    ensure(tick.event.actor_id != board.req.member.pk, "请由另一名主管核实。")
    event = f.stamp(board, r, "assess", d, ticket=tick.number, outcome=d["decision"])
    accepted = d["decision"] == "accept"
    revise(tick, state="accepted" if accepted else "returned", decision=event)
    revise(r, last_at=event.at)
    record_event(board.req, tick, "yard_assess", visit=r.number, result=tick.state)
    if accepted:
        f.resolve(board, r, f.SCALE, d["evidence"])

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Interrupt on the quay, retain discharged legs and route the remaining freight."""

from datetime import timedelta

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..controls.registers import independent
from . import common as c
from . import notices, routes
from .models import RiverLoad, RiverNoticeEvent, RiverRecovery

BOARD = "river-recovery"
KINDS = {
    "roll": "甩载|Rolled cargo",
    "miss": "误接|Missed transfer",
    "suspend": "航次取消或暂停|Service suspended",
    "refuse": "码头拒绝作业|Terminal rejection",
}
STATES = {
    "draft": "待复核|Pending review",
    "active": "待接续|Awaiting replacement",
    "rejected": "退回|Declined",
    "done": "已接续|Reassigned",
}


def unfinished(order, at):
    original = order.plans.get(state="active")
    prior = getattr(original, "rescue", None)
    c.actual(at, prior.booked if prior else order.confirmed)
    hops = (
        original.hops.select_related("first__terminal", "last__terminal", "run")
        .prefetch_related("loads")
        .order_by("seq")
    )
    origin = prior.terminal if prior else order.origin
    ready = max(order.ready, prior.ready if prior else order.confirmed)
    target = None
    for hop in hops:
        rows = [x for x in hop.loads.all() if x.active]
        status = {x.state for x in rows}
        if status == {"unloaded"} and not target:
            origin = hop.last.terminal
            latest = max(x.unloaded for x in rows)
            ensure(latest <= at, "报障早于实际转交。")
            ready = latest + timedelta(minutes=origin.transfer)
        else:
            ensure(status == {"reserved"}, "已接装部分货物或仍有在船货物，请核对实际交接。")
            if not target:
                target = hop
    ensure(target and target.first.terminal_id == origin.pk, "无可释放的后续承运段。")
    return original, target, origin, max(ready, at)


def report(board, r, d):
    previous, target, place, ready = unfinished(r, d["at"])
    ensure(d["visit"] == target.first.visit, "请核对失败航次的访问号。")
    ensure(
        d["ready"] >= ready and d["ready"] < d["deadline"], "改配就绪早于交接、报告或晚于到达时限。"
    )
    ensure(d["kind"] != "miss" or place.pk != r.origin_id, "尚未抵达中转码头。")
    if r.leg_id:
        after = r.shipment.legs.filter(sequence=r.leg.sequence + 1, void_reason="").first()
        ensure(not after or d["deadline"] <= after.depart_at, "改配后与下一运输段冲突。")
    args = {k: v for k, v in d.items() if k != "visit"}
    issue = board.add(
        RiverRecovery,
        "IWX",
        order=r,
        previous=previous,
        hop=target,
        terminal=place,
        author=board.req.member,
        **args,
    )
    request_action(
        board.req,
        route(BOARD, issue.pk),
        "river-review",
        r.number + " · 复核未装货物的接管与改配",
        shipment=r.shipment,
    )
    return BOARD, issue


def review(board, r, d):
    independent(board, r)
    order = r.order
    ok = d["decision"] == "accept"
    if ok:
        ensure(d["at"] and d["reference"], "需附原承运人撤回确认与时间。")
        c.actual(d["at"], r.at)
        ensure(d["at"] < r.deadline, "原时限已过，请退回并重新核实新时限。")
        previous, target, place, ready = unfinished(order, r.at)
        ensure(
            previous == r.previous and target == r.hop and place == r.terminal and ready <= r.ready,
            "待改配货物或衔接点已变化。",
        )
        loads = RiverLoad.objects.filter(hop__plan=previous, hop__seq__gte=target.seq, active=True)
        ensure(
            not RiverNoticeEvent.objects.filter(notice__load__in=loads, at__gt=d["at"]).exists(),
            "撤回确认早于原预报处理回执。",
        )
        notices.release(board, loads)
        loads.update(active=False, state="removed")
        for hop in previous.hops.filter(seq__gte=target.seq).select_related("run"):
            revise(hop.run)
            record_event(board.req, hop.run, "recover", order=order.number, reference=r.number)
        revise(previous, state="replaced", reason=r.number)
        revise(order, state="stranded")
        resolve_action(board.req, route(c.ORDERS, order.pk), "river-risk", "待改配")
        request_action(
            board.req,
            route(BOARD, r.pk),
            "river-resume",
            order.number + " · " + r.terminal.code + " 办理接续运输",
            shipment=order.shipment,
        )
    else:
        ensure(not d["at"] and not d["reference"], "退回时不应指定撤回时间和编号。")
        revise(order)
    revise(
        r,
        state="active" if ok else "rejected",
        reviewer=board.req.member,
        decision=d["evidence"],
        released=d["at"],
        release_ref=d["reference"],
    )
    resolve_action(board.req, route(BOARD, r.pk), "river-review", d["evidence"])
    record_event(board.req, order, "recovery_review", reference=r.number, decision=d["decision"])


def extend(board, r, d):
    from datetime import datetime

    independent(board, r)
    last = datetime.fromisoformat(r.extensions[-1]["at"]) if r.extensions else r.released
    c.actual(d["at"], last)
    ensure(d["deadline"] > max(r.deadline, d["at"]), "请核对新的延期时限。")
    if r.order.leg_id:
        after = r.order.shipment.legs.filter(
            sequence=r.order.leg.sequence + 1, void_reason=""
        ).first()
        ensure(not after or d["deadline"] <= after.depart_at, "改配后与下一运输段冲突。")
    ensure(all(x["reference"] != d["reference"] for x in r.extensions), "该延期凭证已经使用。")
    change = dict(
        reference=d["reference"],
        before=r.deadline.isoformat(),
        deadline=d["deadline"].isoformat(),
        at=d["at"].isoformat(),
        actor=board.req.user.username,
        evidence=d["evidence"],
    )
    revise(
        r, extensions=[*r.extensions, change], deadline=d["deadline"], ready=max(r.ready, d["at"])
    )


def resume(board, r, d):
    from datetime import datetime

    c.actual(
        d["at"], datetime.fromisoformat(r.extensions[-1]["at"]) if r.extensions else r.released
    )
    ensure(r.order.state == "stranded", "委托已改配。")
    plan = routes.reserve(board, r.order, d, rescue=r)
    ensure(d["at"] <= plan.start, "新承运确认晚于接续作业开始。")
    ensure(
        d["reference"] != r.order.booking
        and not r.order.recoveries.filter(new_ref=d["reference"]).exists(),
        "请核对新的改配凭据编号。",
    )
    revise(
        r,
        state="done",
        booked=d["at"],
        new_ref=d["reference"],
        booking_evidence=d["evidence"],
        replacement=plan,
    )
    resolve_action(board.req, route(BOARD, r.pk), "river-resume", d["evidence"])
    record_event(board.req, r.order, "replaced", reference=r.number, plan=plan.number)

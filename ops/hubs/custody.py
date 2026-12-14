# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One vehicle event, multiple bills. Receiving and short-landed claims stay independent."""

from django.utils import timezone

from ..access import record_event, revise
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..localization import message as localized
from ..models import Stage
from ..product import tracked
from .common import available, current, path, ready_at, required, touch
from .models import HandOff


def missed(req, plan, run, why):
    job = plan.shipment
    request_action(
        req,
        path(plan),
        "missed",
        f"{plan.number} · 接驳需重排 · {run.service}",
        why,
        shipment=job,
        owner=job.owner,
    )
    if plan.state == "reserved" or (
        plan.state == "transit" and not plan.passages.filter(state="sent").exists()
    ):
        revise(plan, state="missed")


def dispatch(board, run, d):
    from ..advance.guards import guard as advance
    from ..carriage.guards import start_haul
    from ..controls.service import guard

    checked = set()

    items = list(
        run.passages.filter(state="reserved").select_related("leg", "plan__shipment").order_by("id")
    )
    ensure(items, "该班次没有预留记录。")
    now = d["sent_at"]
    ensure(now <= timezone.now(), "启运时间在将来。")
    for p in items:
        plan = p.plan
        job = plan.shipment
        guard(job, day=timezone.localdate(now))
        advance(job, "depart", now, checked)
        from ..operator_hooks import transit_gate

        transit_gate(job, "depart", now)
        ensure(
            job.stage == Stage.DEPARTED and plan.state in ("transit", "reserved"),
            localized("请核对 {0} 启运节点和异常。", job.number),
        )
        ensure(available(run, required(job)), "站点或代理不能承接当前货物。")
        seq = p.leg.sequence
        prev = current(plan)[seq - 2] if seq > 1 else None
        ensure(not prev or prev.state == "done", localized("{0} 上一段交接未完成。", job.number))
        if not prev:
            start_haul(job, now)
        if prev and tracked(board.ws, "stock"):
            from ..warehouse.relay import hand_over

            hand_over(board, prev, p, now, d["evidence"])
        ready = ready_at(prev) if prev else plan.ready
        ensure(now >= max(ready, plan.ready), localized("{0} 尚未满足备货或换装时间。", job.number))
        ensure(
            not job.milestones.filter(occurred_on__gt=timezone.localdate(now)).exists(),
            "班次出发早于全程启运。",
        )
        revise(
            p.leg, departed_at=now, dispatch_evidence=d["evidence"], departed_by=board.req.member
        )
        revise(p, state="sent")
        revise(plan, state="transit")
        touch(board.req, job, "hub_dispatch", plan=plan.number, run=run.number, at=now)
    revise(run, state="sent", sent_by=board.req.member, **d)


def tally(p):
    live = [x for x in p.receipts.all() if not x.void_reason]
    return (
        sum(x.packages for x in live),
        sum(x.damaged for x in live),
        max([x.received_at for x in live], default=None),
    )


def expected(p):
    if p.leg.sequence == 1:
        return p.plan.shipment.packages
    return p.plan.passages.get(leg__sequence=p.leg.sequence - 1, state="done").forwarded


def receipt(board, r, d):
    p = d.pop("passage")
    now = d["received_at"]
    ensure(
        p.run_id == r.pk and p.state == "sent" and r.sent_at <= now <= timezone.now(),
        "请按本班启运顺序办理接收。",
    )
    ensure(
        d["damaged"] <= d["packages"] and (not d["damaged"] or d["note"]),
        "货损不能大于实收，且须注明情况。",
    )
    ensure(not p.receipts.filter(mark=d["mark"], void_reason="").exists(), "该交接批次已签收。")
    board.add(HandOff, passage=p, actor=board.req.member, **d)
    revise(p)
    revise(p.plan)


def complete(board, run, p, at, pieces, reason):
    req = board.req
    plan = p.plan
    job = plan.shipment
    revise(
        p, state="done", forwarded=pieces, released_at=at, resolved_by=req.member, resolution=reason
    )
    resolve_action(req, path(plan), "tally", reason)
    rows = current(plan)
    remaining = rows[p.leg.sequence :]
    revise(plan, state="transit" if remaining else "done")
    if remaining:
        if tracked(req.workspace, "stock"):
            from ..warehouse.relay import onboard

            onboard(board, p)
        first = remaining[0].run
        if any(s.run.state == "cancelled" for s in remaining) or first.depart < ready_at(p):
            missed(req, plan, first, "后续班次已撤销或可用换装时间不足。")
    touch(
        req,
        job,
        "hub_receive",
        plan=plan.number,
        run=run.number,
        at=at,
        pieces=pieces,
        reason=reason,
    )
    if not remaining and pieces < job.packages:
        from ..carriage.outturn import sync

        sync(req, job)
    if not run.passages.exclude(state__in=("done", "void")).exists():
        latest = max(
            x.leg.arrived_at for x in run.passages.filter(state="done").select_related("leg")
        )
        revise(run, state="done", received_at=latest)
        record_event(req, run, "complete", plan.number, at=latest)
    else:
        revise(run)


def close(board, run, d):
    p = d["passage"]
    ensure(p.run_id == run.pk and p.state == "sent", "当前票已结收或有待处置的异常。")
    count, damaged, at = tally(p)
    ensure(at is not None, "请先核对各批次，包括整票短少登记。")
    plan = p.plan
    job = plan.shipment
    planned = expected(p)
    if p.leg.destination == job.destination:
        from ..advance.guards import guard as advance

        advance(job, "arrive", at)
        from ..operator_hooks import transit_gate

        transit_gate(job, "arrive", at)
    revise(p.leg, arrived_at=at, arrival_evidence=d["evidence"], arrived_by=board.req.member)
    if planned != count or damaged:
        reason = f"{run.number} · 应到 {planned} 件 · 实收 {count} 件 · 货损 {damaged} 件"
        request_action(
            board.req,
            path(plan),
            "tally",
            f"{job.number} · 到站差异",
            reason,
            shipment=job,
            owner=job.owner,
        )
        revise(p, state="hold", reason=reason)
        revise(plan, state="hold")
        touch(board.req, job, "hub_exception", plan=plan.number, run=run.number, reason=reason)
    else:
        complete(board, run, p, at, count, d["evidence"])


def resolve(board, plan, d):
    p = plan.passages.select_related("run", "leg", "plan__shipment").get(state="hold")
    count, damaged, at = tally(p)
    ensure(p.leg.arrived_by_id != board.req.member.pk, "到站差异须由另一位主管复核。")
    ensure(at <= d["released"] <= timezone.now(), "核准时间应在接收之后且不晚于当前时间。")
    ensure(
        d["forwarded"] <= min(count, expected(p)),
        "续运件数不得超过应到及实收。缺件补到请退回重核。",
    )
    complete(board, p.run, p, d["released"], d["forwarded"], d["evidence"])
    plan.refresh_from_db()


def reopen(board, plan, d):
    p = plan.passages.select_related("leg", "run").get(state="hold")
    record_event(
        board.req,
        p,
        "recount",
        plan.number,
        prior=p.reason,
        at=p.leg.arrived_at,
        actor=p.leg.arrived_by_id,
        evidence=p.leg.arrival_evidence,
        reason=d["evidence"],
    )
    revise(p.leg, arrived_at=None, arrival_evidence="", arrived_by=None)
    revise(p, state="sent", reason="")
    revise(p.run)
    revise(plan, state="transit")

# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..access import revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from . import common as c
from . import fleet, quays, solver
from .models import RiverCall, RiverRotationLog, RiverVoyage

STATES = {
    "planned": "内部预留|Reserved",
    "requested": "待码头回复|Waiting for terminals",
    "booked": "已确认|Confirmed",
    "recall": "待撤约|Recall pending",
    "released": "已释放|Released",
    "void": "已注销|Voided",
    "moving": "执行中|Operating",
    "done": "已完成|Completed",
}
CALLS = {
    "planned": "预留|Held",
    "requested": "待回执|Requested",
    "accepted": "接受|Confirmed",
    "rejected": "拒绝|Rejected",
    "cancelled": "已撤回|Cancelled",
    "arrived": "作业中|Working",
    "departed": "已离泊|Departed",
}
ACTIONS = {
    "plan": "排程|Planned",
    "request": "预约|Requested",
    "accept": "受理|Accepted",
    "reject": "拒绝|Rejected",
    "recall": "申请撤约|Recall initiated",
    "cancel": "撤销回执|Cancellation receipt",
    "void": "注销|Voided",
}
RESPONSES = {"accept": ACTIONS["accept"], "reject": ACTIONS["reject"]}


def current(r):
    return (
        r.calls.filter(revision=r.revision)
        .select_related("terminal__operator", "window__terminal__operator")
        .order_by("seq")
    )


def log(board, r, kind, d, call=None, **details):
    board.add(
        RiverRotationLog,
        run=r,
        revision=r.revision,
        call=call,
        actor=board.req.member,
        kind=kind,
        at=d.get("at", timezone.now()),
        reference=d.get("reference", ""),
        evidence=d["evidence"],
        details=details,
    )


def plan(board, r, d):
    data, path = solver.recover(board, r, d["snapshot"])
    fields = dict(
        formation=data["formation"],
        voyage=data["voyage"],
        start=path[0].start,
        end=path[-1].end,
        latest=data["latest"],
        plan=solver.inputs(data),
        evidence=d["evidence"],
        author=board.req.member,
    )
    if r:
        ensure(
            r.state == "released"
            and r.formation == data["formation"]
            and r.voyage == data["voyage"],
            "原航次或合同已变更。",
        )
        revise(r, revision=r.revision + 1, state="planned", requested=None, reference="", **fields)
    else:
        r = board.add(RiverVoyage, "IWV", **fields)
    for seq, v in enumerate(path, 1):
        row = data["stops"][v.step]
        board.add(
            RiverCall,
            run=r,
            revision=r.revision,
            seq=seq,
            window=v.window,
            terminal=v.window.terminal,
            start=v.start,
            end=v.end,
            sail=v.sail,
            idle=v.idle,
            moves=row["moves"],
            loose=row["loose"],
        )
    log(board, r, "plan", d, conditions=r.plan)
    return r


def ready(r):
    from .changes import open_run

    open_run(r)
    calls = list(current(r))
    ensure(calls and all(x.held for x in calls), "挂靠已释放。")
    fleet.usable_set(
        r.formation,
        c.local(calls[0].terminal, r.start).date(),
        c.local(calls[-1].terminal, r.end).date(),
    )
    for x in calls:
        quays.available(x.window)
    ensure(
        not solver.rotations(r.workspace, r.formation, r.start, r.end, r.pk).exists(),
        "航次占用冲突。",
    )
    return calls


def request(board, r, d):
    c.actual(d["at"])
    ensure(d["at"] <= r.start, "预约不能晚于首站作业时间。")
    for x in ready(r):
        revise(x, state="requested")
    revise(r, state="requested", requested=d["at"], reference=d["reference"])
    log(board, r, "request", d)


def follow(board, r):
    path = route(c.RUNS, r.pk)
    if current(r).filter(state__in=("requested", "accepted")).exists():
        revise(r, state="recall")
        request_action(board.req, path, "river-recall", r.voyage + " · 撤回未释放的挂靠预约")
    else:
        current(r).update(held=False)
        revise(r, state="released")
        resolve_action(board.req, path, "river-recall", "码头预约均已解除")
        quays.update(board, r)


def respond(board, r, d):
    x = current(r).filter(seq=d["seq"], state="requested").first()
    ensure(x, "未找到对应待受理的预约。")
    c.actual(d["at"], r.requested)
    ok = d["response"] == "accept"
    if ok:
        ensure(d["visit"] and d["at"] <= r.start, "受理须提供访问号，时间不得晚于首站作业。")
        ensure(
            d["start"] == x.start and d["end"] == x.end, "回执时段与计划不一致，请按实际回复改约。"
        )
        ready(r)
        revise(x, state="accepted", visit=d["visit"])
    else:
        ensure(not any(d[k] for k in ("start", "end", "visit")), "拒绝受理无需访问号和时间段。")
        revise(x, state="rejected")
    log(board, r, d["response"], d, call=x)
    if not ok:
        follow(board, r)
    elif not current(r).exclude(state="accepted").exists():
        revise(r, state="booked")


def unbound(r):
    from .changes import open_run

    open_run(r)
    ensure(not r.hops.filter(loads__active=True).exists(), "该航次已有配载，请先核实并释放。")
    ensure(not r.calls.filter(arrived__isnull=False).exists(), "航次已经开始。")


def recall(board, r, d):
    unbound(r)
    c.actual(d["at"], r.requested)
    latest = r.logs.filter(revision=r.revision, kind="accept").order_by("-at").first()
    ensure(not latest or latest.at <= d["at"], "撤回申请早于已记录的回执。")
    log(board, r, "recall", d)
    follow(board, r)


def cancel(board, r, d):
    x = current(r).filter(seq=d["seq"], state__in=("requested", "accepted")).first()
    ensure(x and x.visit == d["visit"], "请核对站序及原访问号。")
    last = (
        r.logs.filter(revision=r.revision, kind__in=("accept", "request", "recall", "reject"))
        .order_by("-at")
        .first()
    )
    c.actual(d["at"], last.at)
    revise(x, state="cancelled")
    log(board, r, "cancel", d, call=x)
    follow(board, r)


def void(board, r, d):
    unbound(r)
    if r.state == "planned":
        current(r).update(held=False, state="cancelled")
    ensure(not r.calls.filter(held=True).exists(), "仍有预约尚未撤销。")
    revise(r, state="void")
    log(board, r, "void", d)
    quays.update(board, r)

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Review, reserve or release an entire route selection inside one workspace write."""

from django.utils import timezone

from ..access import Conflict, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, ensure
from . import cartage, intake
from .models import RoadPlan, RoadRun, RoadStop
from .routing import END_STATES
from .solver import Work

PLANS = "route-plans"
RUNS = "road-runs"
STATES = {
    "reserved": "已预留|Reserved",
    "active": "执行中|In progress",
    "warning": "待重核|Check required",
    "complete": "已完成|Complete",
    "void": "已撤回|Withdrawn",
}


def parameters(data):
    return dict(
        matrix=data["matrix"].pk,
        focus=data["focus"],
        history=data["history"],
        orders=[intake.references(x) for x in data["orders"]],
        teams=[intake.references(x) for x in data["teams"]],
    )


def totals(solution):
    return dict(
        count=len(solution.delivered),
        fleet=len(solution.trips),
        cost=num(solution.cost),
        km=num(solution.km),
        empty=num(solution.empty),
        slack=solution.slack,
        minutes=solution.minutes,
    )


def export(v, t):
    return dict(
        shift_id=v.s.pk,
        origin_id=v.origin.pk,
        destination_id=v.destination.pk,
        start=v.start.isoformat(),
        end=t.at.isoformat(),
        km=num(t.km),
        empty=num(t.empty),
        toll=num(t.toll),
        cost=num(t.cost),
        currency=v.matrix.currency,
        drive=t.drive,
        pause=t.pause,
        slack=t.slack,
        waiting=t.waiting,
        peak=num(t.peak),
        stops=[x.dump() for x in t.stops],
        evidence=v.evidence,
        terms=intake.references(v.data),
        reserved_km=num(v.km),
        reserved_drive=v.drive,
    )


def choices(board, d, replacing=None):
    if replacing:
        # Only orders actually carried on this run can be moved.
        d["orders"] = [
            dict(order=x.order, pinned=None)
            for x in replacing.stops.filter(kind="pickup")
            .select_related("order")
            .order_by("sequence")
        ]
        ensure(all(x["shift"] != replacing.shift for x in d["teams"]), "改派请选择其他班次。")
    work = Work(board, d, replacing=bool(replacing))
    if replacing:
        work.inputs["replacing"] = (replacing.pk, replacing.version)
    candidates = work.candidates(d["focus"])
    query = parameters(d)
    results = []
    for focus, sol in candidates:
        trips = [export(v, t) for v, t in sol.trips]
        report = totals(sol) | dict(
            selected=focus,
            skipped=work.problems(sol),
            excluded=work.reasons,
            clipped=work.clip,
            evaluations=work.visited,
            candidates=work.complete,
            history=len(work.history.proof),
            alternatives=[totals(other) | dict(focus=objective) for objective, other in candidates],
        )
        signature = canonical_digest(query, trips, report, work.inputs)
        results.append((sol, trips, report, signature))
    return work, query, results


def warn(board, plan, reason):
    if plan.state in ("complete", "void"):
        return
    revise(plan, state="warning", reason=reason)
    path = route(PLANS, plan.pk)
    resolve_action(board.req, path, "route-plan", "warning")
    request_action(board.req, path, "route-plan", plan.number + " · 核实派车", reason)


def sync(board, plan):
    q = plan.runs.exclude(state__in=["declined", "void"])
    if not q.exists():
        state = "void"
    elif not q.exclude(state__in=["complete", "closed"]).exists():
        state = "complete"
    elif q.exclude(state="planned").exists():
        state = "active"
    else:
        state = "reserved"
    if state not in ("complete", "void") and plan.state == "warning":
        return
    revise(plan, state=state)
    path = route(PLANS, plan.pk)
    resolve_action(board.req, path, "route-plan", state)
    if state == "reserved":
        request_action(
            board.req,
            path,
            "route-plan",
            plan.number + " · 安排派发",
            due=timezone.localdate(q.order_by("start").first().start),
            urgent=False,
        )


def install(board, d, replacing=None):
    selected = d.pop("snapshot")
    evidence = d.pop("evidence")
    partial = d.pop("partial")
    work, query, candidates = choices(board, d, replacing)
    for sol, trips, report, signature in candidates:
        if signature == selected:
            break
    else:
        raise Conflict("候选班次、路段、预测样本或委托依据已有变化，请重新计算。")
    ensure(partial or not report["skipped"], "部分委托尚未分配，请确认保留。")
    if replacing:
        ensure(not report["skipped"], "改派须覆盖原运次所有委托。")
        release(board, replacing, evidence)
        revise(replacing.shift)
        for x in work.all.values():
            x.refresh_from_db()
        report["replaces"] = replacing.number
    record = board.add(
        RoadPlan,
        "RPL",
        matrix=d["matrix"],
        query=query,
        actor=board.req.member,
        focus=report["selected"],
        snapshot=signature,
        summary=report | {"inputs": work.inputs},
        evidence=evidence,
    )
    for data, (vehicle, tour) in zip(trips, sol.trips, strict=True):
        attrs = {
            k: data[k]
            for k in (
                "km",
                "empty",
                "drive",
                "pause",
                "waiting",
                "slack",
                "peak",
                "cost",
                "currency",
            )
        }
        run = board.add(
            RoadRun,
            "RUN",
            plan=record,
            shift=vehicle.s,
            origin=vehicle.origin,
            destination=vehicle.destination,
            start=vehicle.start,
            end=tour.at,
            snapshot=data,
            **attrs,
        )
        visits = [
            RoadStop(workspace=board.ws, run=run, sequence=n, **x)
            for n, x in enumerate(data["stops"], 1)
        ]
        RoadStop.objects.bulk_create(visits)
        for pk in sorted(tour.covered):
            r = work.all[pk]
            ensure(r.state == "open", "委托已被占用。")
            revise(r, state="planned")
            cartage.task(board, r)
        revise(vehicle.s)
    sync(board, record)
    return record


def release(board, run, reason, *, declined=False):
    ensure(
        run.state in ("planned", "offered", "accepted") and not run.began,
        "运次已有实绩，不能直接解除。",
    )
    for x in run.stops.select_related("order__shipment").order_by("sequence"):
        if x.kind == "pickup":
            ensure(x.order.state in ("planned", "released"), "委托已有交接实绩。")
            revise(x.order, state="open")
            cartage.task(board, x.order, alert=True)
        revise(x, state="void")
    target = "declined" if declined else "void"
    revise(run, state=target, reason=reason)
    from ..yard.bookings import on_release

    on_release(board, run)
    resolve_action(board.req, route(RUNS, run.pk), "road-run", target)
    sync(board, run.plan)


def unassign(board, s, reason):
    for run in s.runs.exclude(state__in=END_STATES):
        release(board, run, reason)


def withdraw(board, r, d):
    active = r.runs.exclude(state__in=END_STATES)
    ensure(
        active.exists() and not active.exclude(state="planned").exists(), "请先核对已派发的运次。"
    )
    for run in active.select_related("shift").order_by("pk"):
        release(board, run, d["evidence"])
        revise(run.shift)
    r.refresh_from_db()
    revise(r, reason=d["evidence"])


def impacted(board, site):
    for plan in (
        RoadPlan.objects.filter(workspace=board.ws, runs__stops__place=site)
        .exclude(state__in=["void", "complete"])
        .distinct()
    ):
        warn(board, plan, site.code + " · 场所可用性发生变化")

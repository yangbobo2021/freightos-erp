# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import next_number, record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..road import places
from . import calendar
from . import common as c
from . import demand as a
from .models import Yard, YardEvent, YardPlan, YardPoint, YardSpan, YardVisit

EVENTS = {
    "arrive": "车辆报到|Check in",
    "refused": "拒绝入场|Refused",
    "follow": "拒绝后跟进|Follow-up",
    "stage": "进入待位|Staging",
    "begin": "开始作业|Begin",
    "finish": "结束占用|Finish",
    "scale": "过磅|Weigh",
    "assess": "复核磅差|Review weight",
    "book": "预约|Booked",
    "retime": "改约|Rescheduled",
    "cancelled": "撤销|Cancelled",
    "missed": "未到|No show",
    "risk": "时段受影响|Time no longer available",
    "clear": "恢复可用|Restored",
}
REVISIONS = {
    "current": "生效|Current",
    "replaced": "历史|Replaced",
    "cancelled": "已撤销|Cancelled",
    "missed": "未到|No show",
    "done": "已完成|Done",
    "refused": "拒绝入场|Refused",
}


def event(board, r, kind, d, **details):
    x = board.add(
        YardEvent,
        "YE",
        visit=r,
        actor=board.req.member,
        kind=kind,
        at=d.get("at", timezone.now()),
        reference=d.get("reference", ""),
        evidence=d["evidence"],
        revision=r.revision,
        details=details,
    )
    record_event(board.req, x, kind, visit=r.number, revision=r.revision)
    return x


def resolve(board, r, msg):
    resolve_action(board.req, route(c.VISITS, r.pk), "yard-replan", msg)


def free(r, state, reason):
    plan = r.plans.get(state="current")
    ensure(
        not r.arrived and not plan.spans.filter(began__isnull=False).exists(),
        "已有进场实绩，不能直接释放预约。",
    )
    plan.spans.update(held=False)
    revise(plan, state=state, reason=reason)


def reserve(board, r, d):
    options, _ = calendar.solve(board, r, d)
    chosen = next((x for x in options if x.key == d["snapshot"]), None)
    ensure(chosen, "场站窗口、预约冲突或业务资料变化，请重新比较。")
    first, last = chosen.steps[0][2], chosen.steps[-1][3]
    fresh = r.pk is None
    if fresh:
        r.author = board.req.member
        r.number = next_number(board.ws, "YV")
        r.evidence = d["evidence"]
        r.start = first
        r.end = last
        r.save()
    else:
        free(r, "replaced", d["evidence"])
        revise(r, state="booked", start=first, end=last, reason="", revision=r.revision + 1)
        resolve(board, r, "已改约")
    plan = board.add(
        YardPlan,
        visit=r,
        author=board.req.member,
        revision=r.revision,
        policy=d["policy"],
        earliest=d["earliest"],
        latest=d["latest"],
        duration=chosen.duration,
        samples=chosen.samples,
        estimate=chosen.estimate,
        snapshot=chosen.key,
        evidence=d["evidence"],
    )
    for i, (phase, p, lo, hi) in enumerate(chosen.steps, 1):
        board.add(YardSpan, plan=plan, point=p, sequence=i, phase=phase, start=lo, end=hi)
    event(
        board,
        r,
        "book" if fresh else "retime",
        dict(evidence=d["evidence"]),
        start=first.isoformat(),
        end=last.isoformat(),
        plan=plan.pk,
    )
    if r.order_id:
        record_event(board.req, r.order, "yard_slot", visit=r.number, revision=r.revision)
    return r


def stop(board, r, d, missed=False):
    c.actual(d["at"])
    state = "missed" if missed else "cancelled"
    if missed:
        ensure(d["at"] > r.start + r.yard.late * a.MINUTE, "尚在约定报到范围内。")
    if r.order_id:
        ensure(
            not r.order.stops.filter(place=r.yard.site, arrived__isnull=False)
            .exclude(state="void")
            .exists(),
            "运次已报到，请核实现有到场记录。",
        )
    free(r, state, d["evidence"])
    revise(r, state=state, last_at=d["at"], reason=d["evidence"])
    event(board, r, state, d)
    resolve(board, r, d["evidence"])


def schedule(r):
    return (
        YardSpan.objects.filter(plan__visit=r, plan__state="current")
        .select_related("point")
        .prefetch_related("point__blocks")
        .order_by("sequence")
    )


def valid(r):
    stop = a.validate(r)
    ensure(
        places.ranges(r.yard.site, r.start, r.end, (r.end - r.start) // a.MINUTE),
        "场所营业时间已变更。",
    )
    steps = list(schedule(r))
    ensure(steps and all(x.held for x in steps), "预约已失效。")
    for x in steps:
        ensure(
            a.compatible(r, x.point, x.phase) and not c.blocked(x.point, x.start, x.end),
            x.point.code + " · 位置不可用。",
        )
        if stop and x.phase == "service":
            lo, hi = a.bounds(stop, x.start - r.start, x.end - x.start)
            ensure(lo <= r.start <= hi, "场站预约与本次派车时间不符。")
    return steps


def recheck(board, visits):
    for r in visits.filter(state__in=a.OPEN).select_related(*a.JOINS).order_by("pk"):
        try:
            valid(r)
        except ValidationError as exc:
            why = str(exc.detail[0])[:300]
            if r.state != "risk" or r.reason != why:
                revise(r, state="risk", reason=why)
                event(board, r, "risk", dict(evidence=why))
                request_action(
                    board.req,
                    route(c.VISITS, r.pk),
                    "yard-replan",
                    r.number + " · " + r.yard.code + " 预约时段需调整",
                    why,
                    shipment=r.shipment,
                )
        else:
            if r.state == "risk":
                revise(r, state="booked", reason="")
                event(board, r, "clear", dict(evidence="重新核实预约可用"))
                resolve(board, r, "资源恢复")


def impacted(board, item):
    visits = YardVisit.objects.filter(workspace=board.ws)
    if isinstance(item, Yard):
        q = visits.filter(yard=item)
    elif isinstance(item, YardPoint):
        q = visits.filter(plans__spans__point=item, plans__spans__held=True).distinct()
    else:
        q = visits.filter(yard__site=item)
    recheck(board, q)
    from . import field

    yard = item if isinstance(item, Yard) else getattr(item, "yard", None)
    if yard:
        field.impacted(board, yard)


def on_release(board, run):
    keys = run.stops.exclude(order=None).values("order_id")
    recheck(board, YardVisit.objects.filter(workspace=board.ws, order_id__in=keys))

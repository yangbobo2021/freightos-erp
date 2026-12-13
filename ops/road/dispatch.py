# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Release a trip, replay its constraints and link field events to the driver duty."""

from datetime import UTC
from decimal import Decimal

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import amount_text as num
from ..boards.freight import ensure
from ..dossiers.common import chronological
from ..models import Role
from . import cartage, plans, roster, routing, shifts, solver
from .models import RoadEvent

EVENTS = {
    "offer": "派发|Offer",
    "accept": "接单|Accept",
    "decline": "退回|Decline",
    "withdraw": "撤回|Withdraw",
    "reassign": "改派|Reassign",
    "begin": "出发|Depart",
    "arrive": "到场|Arrive",
    "start": "开始交接|Begin handling",
    "batch": "批次交接|Hand over",
    "depart": "离场|Leave site",
    "finish": "回场|Finish",
    "incident": "现场异常|Incident",
    "resolve": "恢复安排|Resolved",
}
STATES = {
    "planned": "待抵达|Pending",
    "arrived": "已到场|Arrived",
    "handling": "交接中|Handling",
    "handled": "待离场|Ready to leave",
    "complete": "已离场|Departed",
    "void": "已取消|Cancelled",
    "diverted": "另行安排|Diverted",
}
KNOWN = ("offered", "accepted", "active", "hold", "complete", "closed")


def operator(board, s):
    return board.req.member.role == Role.DRIVER or not any(
        x.account_id and x.account.active and x.account.role == Role.DRIVER for x in s.crew
    )


def next_stop(run):
    return (
        run.stops.filter(sequence=run.current)
        .select_related(
            "place__warehouse",
            "road",
            "order__shipment",
            "order__previous",
            "order__outbound",
            "order__container",
        )
        .first()
    )


def timeline(run):
    return list(
        run.stops.select_related(
            "place__warehouse",
            "road",
            "order__shipment",
            "order__previous",
            "order__loading",
            "order__unloading",
            "order__outbound",
            "order__container",
        ).order_by("sequence")
    )


def check_stop(run, data, expected, *, check_slot=True):
    x = next_stop(run)
    ensure(x and x.state == expected and x.sequence == data["sequence"], "请刷新并按当前站序操作。")
    if check_slot:
        ensure(data["site"].casefold() == x.place.code.casefold(), "现场代码与当前站点不符。")
    return x


def track(board, run, event, d, stop=None, **extra):
    stamp = d.get("at", timezone.now())
    chronological(stamp, run.last_at)
    proof = d["evidence"]
    item = board.add(
        RoadEvent,
        "REV",
        run=run,
        stop=stop,
        kind=event,
        actor=board.req.member,
        at=stamp,
        reference=d.get("reference", ""),
        pieces=d.get("pieces", 0),
        witness=d.get("witness", ""),
        evidence=proof,
        details=extra,
    )
    revise(run, last_at=stamp)
    return item


def task(board, run):
    path = route(plans.RUNS, run.pk)
    resolve_action(board.req, path, "road-run", run.state)
    if run.state in routing.END_STATES:
        return
    x = next_stop(run)
    urgent = run.state == "hold"
    when = run.start if not run.began else (x.end if x else run.end)
    title = {
        "planned": "调度派车",
        "offered": "跟进接单",
        "accepted": "等待出车",
        "active": "跟进站次",
        "hold": "核实异常",
    }[run.state]
    if x and run.began:
        title += " · " + str(x.sequence) + " " + x.place.code
    request_action(
        board.req,
        path,
        "road-run",
        run.number + " · " + title,
        due=timezone.localdate(when),
        urgent=urgent or when < timezone.now(),
    )


def replay(board, run, departure):
    """Use the stored sequence. Recalculate feasibility without changing the agreed route."""
    s = run.shift
    ensure(s.state in ("ready", "active") and not s.flagged, "请先确认班次并处理异常。")
    ensure(run.plan.state not in ("void", "warning"), "原配车计划待核实，请先重新安排。")
    steps = timeline(run)
    cfg = run.snapshot["terms"]
    row = dict(
        shift=s,
        origin=run.origin,
        destination=run.destination,
        depart=departure,
        **{k: Decimal(cfg[k]) for k in ("fixed", "hourly", "per_km")},
    )
    orders = [dict(order=x.order) for x in steps if x.kind == "pickup"]
    for x in orders:
        ensure(
            x["order"].state == ("planned" if run.state == "planned" else "released"),
            "请核对委托当前状态。",
        )
    data = dict(
        matrix=run.plan.matrix, teams=[row], orders=orders, history=run.plan.query["history"]
    )
    work = solver.Work(board, data, replay=True)
    for k in work.all:
        if k not in work.jobs:
            raise ValidationError(work.all[k].number + " · " + work.why[k].get(0, "委托已变化。"))
    try:
        v = routing.Vehicle(work, row, departure, replay=routing.shift_budget(s, omit=run.pk))
        t = v.initial
        for x in steps:
            code = x.order_id if x.kind == "pickup" else -x.order_id if x.kind == "drop" else 0
            if code and x.order_id not in v.allowed:
                raise ValidationError(work.why[x.order_id].get(s.number, "请核对委托与车辆。"))
            t = v.extend(t, code)
            last = t.stops[-1]
            ensure(
                x.place_id == last.site.pk and (last.edge.pk if last.edge else None) == x.road_id,
                "路段或站点已变化。",
            )
    except routing.NotFeasible as ex:
        raise ValidationError(str(ex)) from ex
    return dict(
        depart=departure.isoformat(),
        end=t.at.isoformat(),
        slack=t.slack,
        drive=t.drive,
        pause=t.pause,
        stops=[x.dump() for x in t.stops],
    )


def offer(board, r, d):
    ensure(r.shift.end > timezone.now(), "班次已过期，请重新排班。")
    chronological(d["at"], r.shift.last_at)
    forecast = replay(board, r, max(d["at"].astimezone(UTC), r.start))
    for x in r.stops.filter(kind="pickup").select_related("order__shipment"):
        revise(x.order, state="released")
        cartage.task(board, x.order)
    revise(r, state="offered", latest=forecast)
    track(board, r, "offer", d, forecast=forecast)
    plans.sync(board, r.plan)
    task(board, r)


def respond(board, r, d):
    shifts.check_activity(board, r.shift)
    chronological(d["at"], r.last_at)
    if d["decision"] == "accept":
        ensure(
            not r.shift.flagged and r.shift.state in ("ready", "active") and d["at"] < r.shift.end,
            "班次不可用。",
        )
        forecast = replay(board, r, max(d["at"].astimezone(UTC), r.start))
        revise(r, state="accepted", latest=forecast)
        track(board, r, "accept", d)
        task(board, r)
    else:
        track(board, r, "decline", d)
        plans.release(board, r, d["evidence"], declined=True)
        revise(r.shift)


def check_actor(board, r, d, *, moving=False):
    s = r.shift
    shifts.check_activity(board, s)
    ensure(s.state == "active", "请先完成出车检查。")
    chronological(d["at"], max(x for x in (s.last_at, r.last_at) if x))
    if moving:
        ensure(not s.flagged, "班次需主管核实，暂缓出发。")


def change(board, s, d, activity, person=""):
    if (s.activity, s.person) == (activity, person):
        return
    shifts.update(
        board, s, dict(at=d["at"], evidence=d["evidence"], activity=activity, person=person)
    )


def touch(s, at):
    if s.last_at != at:
        revise(s, last_at=at)


def travel(board, r, d):
    x = next_stop(r)
    s = r.shift
    at = d["at"].astimezone(UTC)
    ensure(x and x.state == "planned", "请核对下一站。")
    ensure(s.activity != "drive", "请先结束前次行驶记录。")
    matrix = r.revised_matrix or r.plan.matrix
    ensure(
        matrix.state == "active" and matrix.start <= at < matrix.end,
        "原路段版本失效，请先核实。",
    )
    ensure(
        x.place.state == "active"
        and (not x.place.warehouse_id or x.place.warehouse.state == "open"),
        "下站不可用。",
    )
    if x.road_id:
        ensure(
            r.plan.state != "warning" or r.latest.get("checked_plan") == r.plan.version,
            "场所或路段发生变化，请调度复核。",
        )
        latest = r.latest.get("stops", [])
        planned = latest[x.sequence - 1]["drive"] if len(latest) >= x.sequence else x.drive
        estimate = max(planned, x.drive)
        ensure(
            at + estimate * routing.MINUTES <= min(s.end, matrix.end),
            "无法在限定时间内抵达，请调度核实。",
        )
        member = board.req.member
        who = d.get("person") or (
            "partner" if member.role == Role.DRIVER and s.relief_id == member.pk else "driver"
        )
        current = roster.elapsed(s, at, segments=True)
        ensure(
            current.get(who, 0) + estimate <= s.rule.continuous,
            "连续驾驶余量不足，请先完成休息或经核实换驾。",
        )
        elapsed = roster.elapsed(s, at)
        ensure(
            elapsed["driven"] + elapsed["shared"] + estimate <= s.drive,
            "驾驶预算不足，请先调整安排。",
        )
        change(board, s, d, "drive", who)
    else:
        change(board, s, d, "work")
    touch(s, at)


def begin(board, r, d):
    check_actor(board, r, d, moving=True)
    s = r.shift
    ensure(
        d["site"].casefold() == r.origin.code.casefold()
        and d["plate"].casefold() == s.power.registration.casefold(),
        "请核对出发场所和实际车牌。",
    )
    previous = s.runs.filter(state__in=["complete", "closed"]).order_by("-ended").first()
    ensure(d["km"] == (previous.closing if previous else s.opening), "请核对上次记录的里程读数。")
    forecast = replay(board, r, d["at"])
    revise(r, began=d["at"], state="active", opening=d["km"], latest=forecast)
    travel(board, r, d)
    track(board, r, "begin", d, km=num(d["km"]), forecast=forecast)
    task(board, r)


def observations(shift, start, end):
    first = roster.elapsed(shift, start)
    last = roster.elapsed(shift, end)
    return sum(last[k] - first[k] for k in ("driven", "shared"))


def finish(board, r, x, d):
    at = d["at"]
    trips = timeline(r)
    last = r.opening
    empty = Decimal(0)
    waiting = driving = late = 0
    for stop in trips:
        if stop.state == "void":
            continue
        if stop.details.get("empty"):
            empty += stop.meter - last
        last = stop.meter
        driving += stop.details.get("observed_drive", 0)
        waiting += roster.minutes(stop.started - stop.arrived) if stop.started else 0
        if stop.handled and stop.order_id and stop.handled > allowance(stop)[1]:
            late += 1
    actual = d["km"] - r.opening
    snapshot = dict(
        r.snapshot,
        actual_km=num(actual),
        actual_empty=num(empty),
        actual_wait=waiting,
        actual_drive=driving,
        late=late,
    )
    revise(r, ended=at, closing=d["km"], state="complete", snapshot=snapshot)
    track(
        board,
        r,
        "finish",
        d,
        x,
        distance=num(actual),
        empty=num(empty),
        waiting=waiting,
        drive=driving,
        late=late,
    )
    plans.sync(board, r.plan)
    task(board, r)


def arrive(board, r, d):
    check_actor(board, r, d)
    x = check_stop(r, d, "planned")
    s = r.shift
    at = d["at"]
    prev = (
        r.stops.filter(sequence__lt=x.sequence).exclude(state="void").order_by("-sequence").first()
    )
    last = prev.meter if prev else r.opening
    depart = prev.departed if prev else r.began
    ensure(
        depart and ((d["km"] > last and at > depart) if x.road_id else d["km"] == last),
        "请按行程核对实到时间与里程，原地作业读数不变。",
    )
    change(board, s, d, "work")
    touch(s, at)
    drive = observations(s, depart, at)
    if x.road_id:
        ensure(drive > 0, "未登记对应驾驶实绩。")
    info = dict(
        x.details,
        observed_drive=drive,
        observed_km=num(d["km"] - last),
        delay=roster.minutes(at - x.arrival),
    )
    revise(x, state="arrived", arrived=at, meter=d["km"], details=info)
    track(board, r, "arrive", d, x, km=num(x.meter), observed_drive=drive)
    if x.meter - s.opening > s.km and not s.flagged:
        shifts.flag(board, s, ["km"])
    if x.kind == "stage":
        revise(x, state="handled", started=at, handled=at)
    if x.kind == "base":
        revise(x, state="complete", started=at, handled=at, departed=at)
        return finish(board, r, x, d)
    task(board, r)


def allowance(x):
    if x.earliest:
        return x.earliest, x.deadline
    o = x.order
    if x.kind == "pickup":
        return o.ready, o.collect_by
    return o.due_from, o.due


def verify_source(x, at):
    o = x.order
    if x.kind == "pickup":
        ensure(o.state == "released", "委托尚未派发或已提取。")
        if p := o.previous:
            ensure(
                p.state == "complete"
                and p.completed <= at
                and p.disposition in ("signed", "handed")
                and p.accepted == p.packages,
                "请核对上段实际货量和完成时刻。",
            )
        if w := o.outbound:
            ensure(
                w.state == "sent" and w.dispatched_at and w.dispatched_at <= at,
                "请先完成仓库实物出库。",
            )
    else:
        ensure(o.state == "collected" and o.collected <= at, "请核对实际提货。")
    if o.container_id:
        ensure(not o.container.returned, "集装箱已经还柜。")


def authorize(x, at):
    first, last = allowance(x)
    ensure(first <= at <= last, "当前不在客户核准窗口，请联系调度。")
    if x.earliest:
        from . import places

        ranges = places.slots(x.place, first, last, x.duration, x.appointment)
    else:
        ranges = cartage.windows(x.order)[0 if x.kind == "pickup" else 1]
    ensure(any(lo <= at <= hi for lo, hi in ranges), "请核对有效营业时间和临时闭场安排。")
    verify_source(x, at)


def start(board, r, d):
    check_actor(board, r, d)
    x = check_stop(r, d, "arrived")
    ensure(not r.shift.flagged or x.kind != "pickup", "班次异常，不可继续接货。")
    at = d["at"]
    authorize(x, at)
    ensure(r.shift.activity != "drive", "须先结束驾驶时段。")
    change(board, r.shift, d, "work")
    touch(r.shift, at)
    revise(x, state="handling", started=at)
    track(board, r, "start", d, x)
    task(board, r)


def handover(board, r, d):
    check_actor(board, r, d)
    x = check_stop(r, d, "handling")
    at = d["at"]
    o = x.order
    ensure(d["order"].upper() == o.number, "扫描委托号与本站不符。")
    ensure(r.shift.activity == "work", "请先结束驾驶或休息并登记在岗。")
    ensure(not r.shift.flagged or x.kind != "pickup", "请先处理班次异常再提货。")
    authorize(x, at)
    ensure(
        not x.events.filter(kind="batch", reference__iexact=d["reference"]).exists(),
        "交接凭据已使用。",
    )
    count = x.packages + d["pieces"]
    ensure(count <= x.expected, "交接件数超过待交数量。")
    final = count == x.expected
    if x.kind == "pickup":
        if final:
            revise(o, collected=at, state="collected")
        else:
            revise(o)
    else:
        returned = o.returned + (d["pieces"] if x.kind == "return" else 0)
        accepted = o.accepted + (d["pieces"] if x.kind == "drop" else 0)
        total = accepted + returned + o.shortage
        ensure(
            total <= o.packages and (total == o.packages) == final, "累计交接数不一致，请先复核。"
        )
        if final:
            status = "handed" if o.onward.exclude(state="void").exists() else "signed"
            if o.shortage:
                status = "short"
            if returned:
                status = "partial_return" if accepted else "returned"
            revise(
                o,
                accepted=accepted,
                returned=returned,
                completed=at,
                state="complete",
                disposition=status,
            )
        else:
            revise(o, accepted=accepted, returned=returned)
    touch(r.shift, at)
    revise(
        x, packages=count, state="handled" if final else "handling", handled=at if final else None
    )
    receipt = track(board, r, "batch", d, x, total=count, final=final)
    from . import proofs

    proofs.create(board, receipt, d)
    cartage.task(board, o)
    task(board, r)
    return receipt


def leave(board, r, d):
    check_actor(board, r, d, moving=True)
    pending = next_stop(r)
    redirected = pending and pending.state == "diverted"
    x = check_stop(r, d, "diverted" if redirected else "handled")
    if x.kind == "stage":
        ensure(d["at"] >= x.arrived + x.duration * routing.MINUTES, "尚未达到经停时长。")
    else:
        ensure(x.packages == x.expected, "交接尚未完成。")
    revise(x, state="diverted" if redirected else "complete", departed=d["at"])
    following = r.stops.filter(sequence__gt=r.current, state="planned").order_by("sequence").first()
    ensure(following, "未找到后续站序。")
    revise(r, current=following.sequence)
    travel(board, r, d)
    track(board, r, "depart", d, x)
    task(board, r)

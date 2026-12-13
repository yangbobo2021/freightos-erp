# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Preserve delivered pieces and replay a proposed recovery from the actual stop."""

from copy import copy
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

from rest_framework.exceptions import ValidationError

from ..access import Conflict, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, ensure
from ..boards.sheets import message
from ..dossiers.common import chronological
from . import cartage, intake, places
from . import dispatch as a
from . import routing as rt
from .models import RoadIssue, RoadStop

ISSUES = "road-issues"
REASONS = {
    "refused": "拒收|Refused",
    "short": "件数短少|Shortage",
    "damage": "货损|Damage",
    "closed": "场所临时关闭|Closed site",
    "delay": "错过时间窗|Missed slot",
    "reschedule": "客户改约|Reschedule",
    "route": "道路或运力变化|Route change",
    "other": "其他|Other",
}
CHOICES = {
    "resume": "本站恢复|Resume at site",
    "retry": "经停后重投|Stage and redeliver",
    "return": "送回提货点|Return to pickup",
    "short": "确认差额|Record shortage",
}
OUTCOMES = {
    "signed": "已签收|Signed",
    "handed": "已接驳|Transferred",
    "partial_return": "部分退回|Partially returned",
    "returned": "全部退回|Returned",
    "short": "有短少|Shortage",
}


def report(board, r, d):
    a.check_actor(board, r, d)
    x = a.next_stop(r)
    ensure(x and x.state in ("arrived", "handling", "handled", "diverted"), "请先记录实际到场。")
    a.check_stop(r, d, x.state)
    ensure(r.shift.activity != "drive", "请在停靠后报告。")
    outstanding = x.expected - x.packages
    if d["kind"] in ("refused", "short"):
        ensure(outstanding > 0, "本站没有剩余交接数量。")
    if d["kind"] == "refused":
        ensure(x.kind == "drop", "请在送货站报告拒收。")
    before = dict(
        order=x.order.state if x.order_id else "",
        stop=x.state,
        sequence=x.sequence,
        packages=x.packages,
        expected=x.expected,
        km=num(x.meter),
        window=[v.isoformat() for v in a.allowance(x)] if x.order_id else [],
    )
    issue = board.add(
        RoadIssue,
        "RIS",
        run=r,
        stop=x,
        reporter=board.req.member,
        at=d["at"],
        kind=d["kind"],
        evidence=d["evidence"],
        pending=outstanding,
        before=before,
    )
    if x.order_id and x.order.state != "complete":
        revise(x.order, state="issue")
        cartage.task(board, x.order, alert=True)
    a.touch(r.shift, d["at"])
    revise(r, state="hold")
    a.track(
        board, r, "incident", d, x, incident=issue.number, reason=issue.kind, remaining=outstanding
    )
    a.task(board, r)
    request_action(
        board.req,
        route(ISSUES, issue.pk),
        "trip-issue",
        issue.number + " · 交接异常",
        shipment=x.order.shipment if x.order_id else None,
    )


def assessable(issue):
    x = issue.stop
    options = ["resume"]
    if issue.pending and x.kind == "drop":
        options += ["retry", "return"]
    if issue.pending and issue.kind == "short" and x.kind in ("pickup", "drop"):
        options.append("short")
    return options


def terms(d):
    return dict(
        earliest=d["earliest"],
        deadline=d["deadline"],
        duration=d["duration"],
        appointment=d["appointment"],
    )


def window(site, d):
    ensure(d["earliest"] and d["deadline"], "请提供客户或接收场所确认的作业窗口。")
    return places.slots(site, d["earliest"], d["deadline"], d["duration"], d["appointment"])


def points(issue, decision, d):
    r, x = issue.run, issue.stop
    stops = a.timeline(r)
    pending = [s for s in stops if s.sequence > x.sequence and s.state == "planned"]
    onboard = {}
    for s in stops:
        if s.sequence >= x.sequence or not s.order_id or s.state != "complete":
            continue
        if s.kind == "pickup" and s.packages:
            onboard[s.order_id] = s.order
        elif s.kind in ("drop", "return"):
            onboard.pop(s.order_id, None)
    new = []
    at = d["at"].astimezone(UTC)
    omit = None
    if decision == "resume" and issue.pending:
        o = x.order
        original = o.state
        o.state = issue.before["order"]
        try:
            a.verify_source(x, at)
        finally:
            o.state = original
        ranges = window(x.place, d)
        _, at, _ = rt.deadline(ranges, at, d["duration"])
    if x.kind == "pickup":
        if decision == "short" and not x.packages:
            omit = next((s for s in pending if s.order_id == x.order_id and s.kind == "drop"), None)
            ensure(omit, "未找到待取消的交付站。")
            pending.remove(omit)
        else:
            onboard[x.order_id] = x.order
    elif x.kind in ("drop", "return") and x.state != "diverted":
        if decision in ("return", "retry"):
            target = x.order.loading if decision == "return" else x.place
            if decision == "retry":
                via = d["via"]
                ensure(via and via != x.place, "重投须提供可核实的经停场所。")
                ensure(not via.appointment or d["stage_ref"], "经停场所需要预约号。")
                new.append(
                    RoadStop(
                        kind="stage",
                        place=via,
                        required=0,
                        duration=d["dwell"],
                        appointment=d["stage_ref"],
                    )
                )
            window(target, d)
            new.append(
                RoadStop(
                    order=x.order,
                    place=target,
                    kind="return" if decision == "return" else "drop",
                    required=issue.pending,
                    **terms(d),
                )
            )
        else:
            onboard.pop(x.order_id, None)
    if decision == "short":
        ensure(
            not x.order.container_id and not x.order.chassis_id,
            "指定整件设备不可通过数量差额处理。",
        )
    return onboard, new + pending, omit, at


def simulate(board, issue, decision, d):
    run = issue.run
    s = run.shift
    x = issue.stop
    asset = d["matrix"] or run.revised_matrix or run.plan.matrix
    ensure(
        asset.state == "active" and asset.currency == run.currency, "须提供有效的同币种路段版本。"
    )
    ensure(s.state == "active" and not s.flagged, "请先复核班次异常。")
    chronological(d["at"], max(s.last_at, run.last_at))
    ensure(
        run.state == "hold"
        and x.sequence == run.current
        and x.expected - x.packages == issue.pending,
        "现场情况已变化。",
    )
    onboard, remaining, omit, start = points(issue, decision, d)
    sites = {x.place_id: x.place, run.destination_id: run.destination}
    jobs = {k: copy(v) for k, v in onboard.items()}
    slots = {}
    durations = {}
    for step in remaining:
        sites[step.place_id] = step.place
        if not step.order_id:
            continue
        o = jobs.setdefault(step.order_id, copy(step.order))
        if step.kind == "return":
            o.unloading = step.place
        code = step.order_id if step.kind == "pickup" else -step.order_id
        if step.earliest:
            slots[code] = places.slots(
                step.place, step.earliest, step.deadline, step.duration, step.appointment
            )
            durations[code] = (step.duration, 0)
        else:
            lo, hi = a.allowance(step)
            n = step.order.load_time if code > 0 else step.order.unload_time
            ref = step.order.pickup_ref if code > 0 else step.order.delivery_ref
            slots[code] = places.slots(step.place, lo, hi, n, ref)
            durations[code] = (
                max(n, rt.roster.minutes(step.end - step.work)),
                step.details.get("work_samples", 0),
            )
    history = rt.History(board.ws, set(sites), run.plan.query["history"])
    errors = []
    ctx = SimpleNamespace(
        matrix=asset,
        jobs=jobs,
        pinned={},
        windows=slots,
        durations=durations,
        history=history,
        reason=lambda key, duty, msg: errors.append(msg),
        arcs={
            (arc.origin_id, arc.destination_id): arc
            for arc in asset.arcs.filter(origin_id__in=sites, destination_id__in=sites)
        },
    )
    row = dict(
        shift=s,
        origin=x.place,
        destination=run.destination,
        depart=start,
        fixed=rt.ZERO,
        **{k: Decimal(run.snapshot["terms"][k]) for k in ("hourly", "per_km")},
    )
    km, drive, continuous, _ = rt.shift_budget(s, omit=run.pk)
    allowance = s.km - km - (x.meter - run.opening)
    ensure(allowance >= 0, "没有剩余里程预算。")
    v = rt.Vehicle(ctx, row, start, replay=(s.km - allowance, drive, continuous, None))
    if errors:
        raise ValidationError(errors[0])
    t = v.initial
    t.load = frozenset(onboard)
    for o in onboard.values():
        t.weight += rt.load_size(o)
        t.volume += o.volume
        t.pallets += o.pallets
    ensure(t.weight <= v.capacity, "当前在车重量超限。")
    itinerary = []
    for step in remaining:
        if step.kind == "stage":
            ranges = places.slots(step.place, start, v.finish, step.duration, step.appointment)
            t = v.extend(t, 0, way=(step.place, ranges, step.duration))
        else:
            code = (
                step.order_id if step.kind == "pickup" else -step.order_id if step.order_id else 0
            )
            t = v.extend(t, code)
        visit = t.stops[-1]
        ensure(visit.site == step.place, "后续交接场所不一致。")
        dump = visit.dump() | dict(kind=step.kind)
        if decision == "short" and x.kind == "pickup" and step.order_id == x.order_id:
            step.required = x.packages
        itinerary.append(
            dict(
                prior=step.pk,
                version=step.version if step.pk else None,
                target=step.place.code,
                slot=step.appointment,
                required=step.expected,
                window=[v.isoformat() for v in [step.earliest, step.deadline]]
                if step.earliest
                else [],
                duration=step.duration,
                record=dump,
            )
        )
    summary = dict(
        decision=decision,
        affected=issue.pending,
        omitted=omit.pk if omit else None,
        at=start.isoformat(),
        finish=t.at.isoformat(),
        drive=t.drive,
        pause=t.pause,
        km=num(t.km),
        empty=num(t.empty),
        slack=t.slack,
        cost=num(t.cost),
        currency=asset.currency,
        matrix=asset.number,
        itinerary=itinerary,
        proof=canonical_digest(history.proof),
    )
    source = [(p.pk, p.version) for p in sites.values()]
    signature = canonical_digest(
        issue.version,
        run.version,
        s.version,
        run.plan.version,
        x.version,
        source,
        asset.version,
        [(k, o.version) for k, o in jobs.items()],
        intake.references(d),
        summary,
    )
    return signature, summary, asset, remaining, omit


def alternatives(board, issue, d):
    errors = []
    choices = []
    for decision in assessable(issue):
        try:
            signature, summary, *_ = simulate(board, issue, decision, d)
        except (rt.NotFeasible, ValidationError) as exc:
            errors.append((decision, message(exc.detail) if hasattr(exc, "detail") else str(exc)))
        else:
            choices.append((decision, signature, summary))
    return choices, errors


def save_remainder(board, issue, summary, remaining, omit):
    run = issue.run
    if omit:
        revise(omit, state="void", details=omit.details | {"omitted_by": issue.number})
    added = sum(1 for x in remaining if not x.pk)
    previous = []
    for i in reversed(range(len(remaining))):
        step = remaining[i]
        if step.pk:
            previous.append(
                dict(
                    pk=step.pk,
                    sequence=step.sequence,
                    place=step.place.code,
                    arrival=step.arrival.isoformat(),
                    end=step.end.isoformat(),
                    km=num(step.km),
                    drive=step.drive,
                )
            )
            if added:
                revise(step, sequence=step.sequence + added)
    for i, (step, leg) in enumerate(zip(remaining, summary["itinerary"], strict=True), 1):
        attrs = leg["record"]
        attrs = dict(attrs, details=attrs["details"] | {"revised_by": issue.number})
        for field in ("arrival", "end", "work"):
            attrs[field] = datetime.fromisoformat(attrs[field])
        if not step.pk:
            board.add(
                RoadStop,
                run=run,
                sequence=run.current + i,
                earliest=step.earliest,
                deadline=step.deadline,
                duration=step.duration,
                required=step.required,
                appointment=step.appointment,
                **attrs,
            )
        else:
            revise(step, required=step.required, **attrs)
    return previous


def apply(board, issue, d):
    decision = d.pop("decision")
    expected = d.pop("snapshot")
    evidence = d.pop("evidence")
    actor = board.req.member
    ensure(actor.pk != issue.reporter_id, "须由独立主管核实。")
    ensure(decision in assessable(issue), "该异常不可采用此处理。")
    try:
        signature, summary, asset, remaining, omit = simulate(board, issue, decision, d)
    except (ValidationError, rt.NotFeasible) as ex:
        raise Conflict("后续行程已不可行，请重新核对。") from ex
    if signature != expected:
        raise Conflict("恢复方案或核对依据已变化。")
    r, x = issue.run, issue.stop
    o = x.order
    at = d["at"]
    active = o and issue.before["order"] != "complete"
    if active:
        ensure(o.state == "issue", "原委托状态已变更。")
        o.state = issue.before["order"]
    if decision == "short":
        o.shortage += issue.pending
        ensure(o.shortage + o.accepted + o.returned <= o.packages, "不能重复确认差额。")
        if x.kind == "pickup" and x.packages:
            o.state = "collected"
            o.collected = at
        else:
            ensure(o.shortage + o.accepted + o.returned == o.packages, "请核对余件。")
            o.state = "complete"
            o.completed = at
            o.disposition = "short"
        revise(
            x,
            state="handled",
            required=x.packages,
            handled=at,
            details=x.details | {"short": issue.pending},
        )
    elif decision in ("return", "retry"):
        revise(
            x,
            state="diverted",
            required=x.packages,
            handled=at,
            details=x.details | {"diverted": issue.pending, "decision": decision},
        )
    elif issue.pending:
        revise(x, **terms(d))
    if active:
        revise(o)
        cartage.task(board, o, alert=decision == "short")
    summary["prior"] = save_remainder(board, issue, summary, remaining, omit)
    summary["parameters"] = intake.references(d)
    summary["snapshot"] = signature
    revise(
        issue,
        state="resolved",
        resolution=evidence,
        decision=decision,
        decided=at,
        reviewer=actor,
        results=summary,
    )
    revise(
        r,
        state="active",
        revised_matrix=asset,
        latest=dict(
            end=summary["finish"],
            checked_plan=r.plan.version,
            incident=issue.number,
            summary=decision,
        ),
    )
    a.touch(r.shift, at)
    a.track(
        board,
        r,
        "resolve",
        dict(at=at, evidence=evidence),
        x,
        incident=issue.number,
        choice=decision,
    )
    a.task(board, r)
    resolve_action(board.req, route(ISSUES, issue.pk), "trip-issue", decision)


def interrupt(board, r, d):
    """Log the actual unplanned stop. The incident review creates a new remaining route."""
    from .models import RoadPlace

    a.check_actor(board, r, d)
    nxt = a.check_stop(r, d, "planned", check_slot=False)
    ensure(nxt.road_id, "请核对是否处于在途行驶区段。")
    site = RoadPlace.objects.filter(workspace=board.ws, code__iexact=d["site"]).first()
    prev = (
        r.stops.filter(sequence__lt=r.current).exclude(state="void").order_by("-sequence").first()
    )
    start = prev.departed if prev else r.began
    origin = prev.place_id if prev else r.origin_id
    opening = prev.meter if prev else r.opening
    ensure(site and site.pk not in (nxt.place_id, origin), "请填写调度确认的中途场所代码。")
    ensure(start < d["at"] and d["km"] > opening, "请核对实际里程和时间。")
    a.change(board, r.shift, d, "work")
    elapsed = a.observations(r.shift, start, d["at"])
    ensure(elapsed > 0, "请先记录实际驾驶时间。")
    for step in r.stops.filter(sequence__gte=r.current).order_by("-sequence"):
        revise(step, sequence=step.sequence + 1)
    at = d["at"]
    distance = d["km"] - opening
    x = board.add(
        RoadStop,
        run=r,
        sequence=r.current,
        place=site,
        kind="stage",
        state="handled",
        meter=d["km"],
        required=0,
        km=distance,
        drive=elapsed,
        pause=0,
        arrival=at,
        work=at,
        end=at,
        arrived=at,
        started=at,
        handled=at,
        duration=0,
        weight=prev.weight if prev else 0,
        volume=prev.volume if prev else 0,
        pallets=prev.pallets if prev else 0,
        details=dict(
            unplanned=True,
            empty=nxt.details.get("empty", False),
            observed_drive=elapsed,
            observed_km=num(distance),
            next=nxt.pk,
        ),
    )
    a.track(board, r, "arrive", d, x, km=num(d["km"]), unplanned=True)
    report(board, r, dict(d, kind="route"))

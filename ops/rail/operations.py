# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Commercial train events. Physical decisions and authority stay with the carrier."""

from collections import defaultdict
from datetime import timedelta

from django.utils import timezone

from ..access import record_event, revise
from ..advance.guards import guard as advance
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..controls.service import guard as screen
from ..models import Stage
from ..transit.process import guard as transit
from . import clearance as gate
from . import common as c
from . import equipment as a
from . import notes, orders, receiving
from . import timetable as t
from .models import RailEvent, RailLoad, RailNote

KINDS = {
    "open": "始发报到|Opened",
    "couple": "车辆编入|Wagons attached",
    "detach": "车辆摘下|Wagons detached",
    "load": "接装核对|Loaded",
    "depart": "发车|Departed",
    "arrive": "到站|Arrived",
    "unload": "卸交核对|Unloaded",
    "finish": "终到交清|Service completed",
    "split": "分离暂存|Separated",
    "miss": "误接|Missed",
    "hold": "整列滞留|Service held",
    "delay": "晚点通报|Delay",
    "clear": "恢复运行|Service resumed",
    "reverse": "始发退回|Returned at origin",
}


def trace(board, train, call, kind, d, *, hop=None, state="present", **details):
    c.chronological(d["at"], train.last_at)
    event = board.add(
        RailEvent,
        "RE",
        train=train,
        call=call,
        hop=hop,
        actor=board.req.member,
        kind=kind,
        details=details,
        **{k: d[k] for k in ("at", "reference", "counterparty", "evidence")},
    )
    revise(train, last_at=event.at, current=call.seq, state=state)
    record_event(
        board.req,
        event,
        kind,
        train.number,
        reference=event.reference,
        call=call.seq,
        hop=hop.pk if hop else None,
    )
    return event


def handling(board, x, event, kind):
    w = x.wagon
    call = event.call
    station = None if kind == "departure" else call.station
    holder = event.train.carrier.name if not station else event.counterparty
    a.record(
        board,
        w,
        kind,
        dict(reference=event.number, at=event.at, evidence=event.evidence, counterparty=holder),
        station,
        train=event.train.number,
        stop=call.seq,
        receipt=event.reference,
        position=x.position,
    )
    revise(w, station=station, last_at=event.at, holder=holder)
    if kind == "couple":
        revise(x, state="coupled")
    elif kind == "detach":
        revise(x, state="released")
        next_slot = t.bookings(w.slots.filter(state="planned")).first()
        if next_slot and next_slot.first.start < event.at + timedelta(minutes=station.transfer):
            request_action(
                board.req,
                route(c.TRAINS, next_slot.train_id),
                "rail-connect",
                w.serial + " · 实际摘下时间影响后续接车",
            )
    record_event(
        board.req,
        w,
        kind,
        event=event.number,
        train=event.train.number,
        station=station.code if station else None,
    )


def open_service(board, train, d):
    stops = t.calls(train)
    t.path_ready(train, stops)
    ensure(train.slots.filter(state="planned").exists(), "请先核实计划车皮。")
    fleet = t.lineup(train)
    t.sectors(stops, fleet, validate=True)
    cargo = list(
        RailLoad.objects.filter(hop__train=train, lot__box__isnull=False)
        .exclude(state="void")
        .select_related("hop__first", "hop__last", "lot__order__shipment")
    )
    for stop in stops[:-1]:
        validate_layouts(fleet, [row for row in cargo if t.on(row.hop, stop.seq)])
    trace(board, train, stops[0], "open", d)
    gate.remind(board, train)


def transfer(board, train, d, couple):
    stop = t.calls(train)[train.current - 1]
    if couple:
        c.valid_station(stop.station, train.gauge)
        rows = train.slots.filter(first=stop, state="planned")
    else:
        rows = train.slots.filter(last=stop, state="coupled")
    rows = list(t.bookings(rows))
    ensure(rows, "没有待编入或摘下的车皮。")
    ensure(len(rows) == d["wagons"], "回执车数与计划不符。")
    if couple:
        ensure(not train.slots.filter(last=stop, state="coupled").exists(), "请先完成本站摘下。")
    for x in rows:
        w = x.wagon
        ensure(w.station_id == stop.station_id, f"{w.serial} · 车皮尚未到站。")
        if couple:
            start = c.local(stop.station, d["at"]).date()
            a.ready(w, start, max(start, t.period(x)[1]))
            ensure(
                not w.slots.filter(state__in=("isolated", "missed")).exists(),
                "该车皮有未决分离或误接。",
            )
            first = t.bookings(w.slots.filter(state__in=t.LIVE)).first()
            ensure(first.pk == x.pk, "请先完成前一班车皮交接。")
            prev = (
                w.events.filter(kind__in=("detach", "isolate", "reverse")).order_by("-at").first()
            )
            if hasattr(x, "relief"):
                ensure(d["at"] >= x.relief.issue.resolved_at, "编入早于改配核准。")
            if prev and prev.station_id == stop.station_id:
                ensure(
                    prev.at + timedelta(minutes=stop.station.transfer) <= d["at"],
                    "车皮未满足站点接续时间。",
                )
        else:
            ensure(
                not x.loads.exclude(state__in=("unloaded", "void")).exists(),
                "车皮上还有待交接货物。",
            )
    kind = "couple" if couple else "detach"
    event = trace(board, train, stop, kind, d, vehicles=[x.wagon.serial for x in rows])
    for x in rows:
        handling(board, x, event, kind)
    t.held_task(board, train)
    if couple and not train.slots.filter(state="planned").exists():
        resolve_action(board.req, route(c.TRAINS, train.pk), "rail-connect", d["evidence"])


def lots(h):
    return list(
        h.loads.exclude(state="void")
        .select_related("lot__box", "slot__wagon", "lot__order__shipment")
        .order_by("lot_id")
    )


def documents(h, at, rows):
    ids = [x.pk for x in rows]
    coverage = list(
        RailNote.objects.filter(
            coverage__active=True, coverage__load_id__in=ids, state="accepted", accepted_at__lte=at
        ).select_related("plan__order__shipment", "plan__order__operator", "predecessor")
    )
    ensure(ids and len(coverage) == len(ids), "每批须有覆盖当前段且不晚于本次作业的承运签认。")
    for n in {n.pk: n for n in coverage}.values():
        notes.fresh(n)
    return sorted({n.number for n in coverage})


def tally(h, d, rows):
    pieces = sum(x.lot.packages for x in rows)
    weight = sum(x.lot.weight for x in rows)
    ensure(
        d["packages"] == pieces and d["weight"] == weight, "交接件数或货物毛重不符，请先核实差异。"
    )
    boxes = {x.lot.box.code: x.lot.seal for x in rows if x.lot.box_id}
    pairs = {v["box"]: v["seal"] for v in d["seals"]}
    ensure(len(pairs) == len(d["seals"]) and pairs == boxes, "请逐箱核实箱号和封志。")
    return dict(packages=pieces, weight=str(weight), boxes=boxes)


def before_rail(order, at):
    leg = order.leg
    if leg and leg.sequence > 1:
        previous = order.shipment.legs.get(sequence=leg.sequence - 1, void_reason="")
        ensure(
            previous.arrived_at and previous.arrived_at <= at, "前段尚未交接，或交接晚于本次装车。"
        )


def pre_load(h, at):
    order = h.plan.order
    job = order.shipment
    ensure(
        job.stage in (Stage.BOOKED, Stage.LOADED, Stage.CLEARED, Stage.DEPARTED),
        "请先核对单票订舱。",
    )
    ensure(at >= order.ready, "接装早于就绪。")
    before_rail(order, at)
    prior = gate.previous(h)
    if prior:
        ensure(
            prior.state == "done"
            and prior.unloaded_at + timedelta(minutes=h.first.station.transfer) <= at,
            "上段未交清或未满足换装衔接时间。",
        )
    orders.validate_booking(order)
    screen(job, day=timezone.localdate(at))
    advance(job, "load", at)


def exchange(board, train, d, load=True):
    hop = d["hop"]
    stops = t.calls(train)
    call = stops[train.current - 1]
    o = hop.plan.order
    rows = lots(hop)
    variance, facts = receiving.validate(hop, d) if not load else (None, None)
    if facts is None:
        facts = tally(hop, d, rows)
    ensure(
        hop.train_id == train.pk and hop.state == ("planned" if load else "arrived"),
        "承运段状态不匹配。",
    )
    ensure((hop.first_id if load else hop.last_id) == call.pk, "应在约定货站办理。")
    ensure(
        all(x.slot.state == "coupled" and x.slot.wagon.station_id == call.station_id for x in rows),
        "车皮尚未编入或不在本站。",
    )
    if load:
        pre_load(hop, d["at"])
        facts["notes"] = documents(hop, d["at"], rows)
        gate.check(hop, stops, train.current, d["at"], "load")
        revise(hop, state="loaded", loaded_at=d["at"])
    else:
        from . import stays

        stays.before_unload(hop, d["at"])
        gate.check(hop, stops, train.current, d["at"], "unload")
        revise(hop, state="done", unloaded_at=d["at"])
    for item in rows:
        revise(item, state="loaded" if load else "unloaded")
    event = trace(board, train, call, "load" if load else "unload", d, hop=hop, **facts)
    if variance:
        revise(variance, state="applied", event=event)
        record_event(board.req, variance, "applied", event=event.number)
    if load:
        revise(o)
    else:
        finish_hop(board, hop, event)
    record_event(board.req, o, event.kind, event=event.number, train=train.number)
    gate.remind(board, train)


def first_movement(board, hop, event):
    r = hop.plan.order
    job = r.shipment
    when = event.at
    ensure(
        job.stage == Stage.DEPARTED
        and job.milestones.filter(
            stage=Stage.DEPARTED, occurred_on__lte=timezone.localdate(when)
        ).exists(),
        job.number + " · 请先核对单票启运与实际日期。",
    )
    before_rail(r, when)
    screen(job, day=timezone.localdate(when))
    advance(job, "depart", when)
    transit(job, "depart", when)
    if hop.seq == 1:
        revise(hop.plan, state="moving")
        leg = r.leg
        if leg:
            ensure(not leg.arrived_at, "铁路段已交付。")
            if not leg.departed_at or leg.departed_at > when:
                revise(
                    leg,
                    departed_at=when,
                    departed_by=board.req.member,
                    dispatch_evidence=event.number + " · " + event.reference,
                )
                record_event(
                    board.req, leg, "depart", job.number, train=event.train.number, when=when
                )
                revise(job)
    revise(hop, state="moving", departed_at=when)
    revise(r, state="moving")
    record_event(board.req, r, "depart", event=event.number)


def finish_hop(board, hop, event):
    r = hop.plan.order
    job = r.shipment
    if hop.plan.hops.filter(seq__gt=hop.seq).exclude(state="void").exists():
        revise(r)
        return
    when = event.at
    if not r.leg_id or r.leg.destination == job.destination:
        advance(job, "arrive", when)
        transit(job, "arrive", when)
    revise(hop.plan, state="done")
    revise(r, state="arrived", last_at=when)
    if r.leg_id and not orders.siblings(r).exclude(state__in=("arrived", "done")).exists():
        leg = r.leg
        last = (
            RailEvent.objects.filter(
                kind="unload", hop__plan__order__in=orders.siblings(r), hop__plan__state="done"
            )
            .order_by("-at", "-pk")
            .first()
        )
        ensure(
            leg.departed_at and last and last.at >= leg.departed_at and not leg.arrived_at,
            "请先核对铁路段起讫实绩。",
        )
        revise(
            leg,
            arrived_at=last.at,
            arrived_by=last.actor,
            arrival_evidence=last.number + " · " + last.reference,
        )
        record_event(board.req, leg, "arrive", job.number, event=last.number, when=last.at)
        revise(job)
    request_action(
        board.req,
        route(c.BOOKINGS, r.pk),
        "rail-pickup",
        r.number + " · 到货通知与提货",
        shipment=job,
        urgent=when > r.deadline,
    )


def validate_layouts(slots, loads):
    used = defaultdict(list)
    for v in loads:
        if v.lot.box_id:
            used[v.slot_id].append(v.lot.order.shipment.equipment)
    for x in slots:
        if used[x.pk]:
            ensure(
                sorted(used[x.pk]) in x.wagon.patterns,
                x.wagon.serial + " · 实际箱位尚未形成核准组合。",
            )


def may_proceed(train):
    ensure(
        not train.incidents.filter(kind="hold", state="open").exists(), "请先核实并解除整列滞留。"
    )


def depart(board, train, d):
    may_proceed(train)
    stops = t.calls(train)
    t.path_ready(train, stops)
    ensure(train.current < len(stops), "末站请办理终到交清。")
    here = stops[train.current - 1]
    ensure(not train.slots.filter(last=here, state="coupled").exists(), "本站车皮尚未摘下。")
    ensure(
        not train.hops.filter(last=here).exclude(state__in=("done", "void", "held")).exists(),
        "本站到货尚未卸交。",
    )
    slots = t.lineup(train)
    moving = [x for x in slots if t.on(x, train.current)]
    ensure(len(moving) == d["wagons"], "车数与出站计划不符。")
    t.sectors(stops, slots, validate=True)
    for x in moving:
        w = x.wagon
        ensure(x.state == "coupled" and w.station_id == here.station_id, "请先编入全部发出车皮。")
        start = c.local(here.station, d["at"]).date()
        a.ready(w, start, max(start, t.period(x)[1]))
    current = list(gate.at(train).filter(last__seq__gt=train.current))
    active = []
    event = trace(
        board, train, here, "depart", d, state="running", vehicles=[x.wagon.serial for x in moving]
    )
    for h in current:
        initial = h.first_id == here.pk and not h.departed_at
        ensure(
            h.state == ("loaded" if initial else "moving"),
            h.plan.order.number + " · 货物尚未装交。",
        )
        gate.check(h, stops, train.current, event.at, "depart")
        rows = lots(h)
        ensure(
            all(x.state == h.state and x.slot.state == "coupled" for x in rows),
            "货批与车皮状态不符。",
        )
        if initial:
            documents(h, event.at, rows)
            first_movement(board, h, event)
            for x in rows:
                revise(x, state="moving")
        else:
            if h.first_id == here.pk:
                documents(h, event.at, rows)
            screen(h.plan.order.shipment, day=timezone.localdate(event.at))
        active.extend(rows)
    validate_layouts(moving, active)
    for x in moving:
        handling(board, x, event, "departure")
    revise(here, outbound=event.at)
    gate.remind(board, train)


def arrive(board, train, d):
    stops = t.calls(train)
    call = stops[train.current]
    moving = [x for x in t.lineup(train) if t.on(x, train.current)]
    ensure(len(moving) == d["wagons"], "到站车数不符，请核查途中摘车。")
    event = trace(board, train, call, "arrive", d, vehicles=[x.wagon.serial for x in moving])
    revise(call, inbound=d["at"])
    for x in moving:
        ensure(x.state == "coupled" and x.wagon.station_id is None, "车皮在途位置异常。")
        handling(board, x, event, "arrival")
    for h in gate.at(train).filter(last=call, state="moving"):
        revise(h, state="arrived", arrived_at=d["at"])
        revise(h.plan.order)
        record_event(board.req, h.plan.order, "arrival", event=event.number)
    gate.remind(board, train)


def complete(board, train, d):
    may_proceed(train)
    stops = t.calls(train)
    ensure(
        train.current == len(stops)
        and not train.hops.exclude(state__in=("done", "void", "held")).exists(),
        "请先完成全程交接。",
    )
    ensure(not train.slots.filter(state__in=t.LIVE).exists(), "请先摘下余车。")
    trace(board, train, stops[-1], "finish", d, state="finished")
    t.held_task(board, train)
    gate.remind(board, train)

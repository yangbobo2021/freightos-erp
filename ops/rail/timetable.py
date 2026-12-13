# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Operational facts and commercial constraints for each leg of a scheduled train."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..controls.registers import independent
from . import common as c
from . import equipment as a
from .models import RailCall, RailSetAside, RailTrain, TrainChange, TrainWagon

LIVE = ("planned", "coupled")
RESERVED = (*LIVE, "isolated", "missed")
DORMANT = ("void", "rejected", "finished")
STATES = {
    "draft": "待审|Draft",
    "open": "开放配载|Open",
    "rejected": "驳回|Rejected",
    "void": "停开|Cancelled",
    "ready": "待发|Ready",
    "running": "在途|En route",
    "present": "在站|At station",
    "finished": "终到|Finished",
}
SLOTS = {
    "planned": "计划|Planned",
    "coupled": "已编入|Attached",
    "released": "已摘下|Released",
    "isolated": "分离待接|Set aside",
    "missed": "误接待办|Missed",
    "separated": "已分离|Separated",
    "replaced": "已改配|Reassigned",
    "void": "撤回|Removed",
}
METHODS = {
    "manual": "人工|Manual",
    "relief": "接续|Relief",
    "light": "空重较低|Less tare",
    "compact": "短车优先|Compact",
    "fit": "匹配需求|Best fit",
}


def available(train):
    return train.state == "open"


def calls(train):
    return list(train.calls.select_related("station__operator").order_by("seq"))


def bookings(q):
    return q.select_related("train", "wagon__owner", "first__station", "last__station").order_by(
        "first__start", "position", "pk"
    )


def lineup(train, live=True):
    return list(bookings(train.slots.filter(state__in=LIVE) if live else train.slots.all()))


def other_work(wagon_ids, skip):
    work = defaultdict(list)
    for x in bookings(
        TrainWagon.objects.filter(wagon_id__in=wagon_ids, state__in=RESERVED).exclude(train=skip)
    ):
        work[x.wagon_id].append(x)
    return work


def connected(w, journey):
    if any(x.state in ("isolated", "missed") for x in journey):
        return False
    location = w.station_id
    when = w.last_at
    for i, x in enumerate(sorted(journey, key=lambda s: s.first.start)):
        if not (i == 0 and x.state == "coupled"):
            if x.first.station_id != location or (when and when > x.first.start):
                return False
        location = x.last.station_id
        when = x.last.end + timedelta(minutes=x.last.station.transfer)
    return True


def period(x):
    a = c.local(x.first.station, x.first.start).date()
    b = c.local(x.last.station, x.last.end).date()
    return min(a, b), max(a, b)


def path_ready(train, stops):
    ensure(train.carrier.active, "请先核实承运方。")
    for i, s in enumerate(stops):
        c.valid_station(
            s.station, train.gauge, categories=train.categories if s.cutoff or s.drop else ()
        )
        ensure(
            s.start <= s.end and (not i or s.start > stops[i - 1].end),
            f"第 {i + 1} 站到开时间不连续。",
        )
        ensure(s.cutoff is None or s.cutoff <= s.end, f"第 {i + 1} 站截单晚于发车。")
        last = i == len(stops) - 1
        ensure(
            not (s.drop and i == 0) and not (s.cutoff and last), "始发站不能卸货，终到站不能接货。"
        )
        ensure(
            all((n is None) == last for n in (s.positions, s.gross, s.length, s.km)),
            "请填写每段发出限额和里程，末站应留空。",
        )


def add_train(board, d):
    rows = d.pop("calls")
    categories = c.picked(d.pop("categories"), "category")
    stops = [RailCall(workspace=board.ws, seq=i, **row) for i, row in enumerate(rows, 1)]
    t = RailTrain(
        workspace=board.ws,
        author=board.req.member,
        origin=stops[0].station,
        destination=stops[-1].station,
        departs=stops[0].end,
        arrives=stops[-1].start,
        categories=categories,
        **d,
    )
    path_ready(t, stops)
    train = board.add(
        RailTrain,
        "RT",
        author=t.author,
        origin=t.origin,
        destination=t.destination,
        departs=t.departs,
        arrives=t.arrives,
        categories=categories,
        **d,
    )
    for s in stops:
        s.train = train
    RailCall.objects.bulk_create(stops)
    request_action(
        board.req,
        route(c.TRAINS, train.pk),
        "rail-run",
        train.service + " · 复核开行",
        urgent=False,
    )
    return train


def review(board, train, d):
    independent(board, train)
    ok = d["decision"] == "accept"
    if ok:
        path_ready(train, calls(train))
    revise(
        train, reviewer=board.req.member, decision=d["evidence"], state="open" if ok else "rejected"
    )
    resolve_action(board.req, route(c.TRAINS, train.pk), "rail-run", d["evidence"])


def on(x, seq):
    return x.first.seq <= seq < x.last.seq


def charged(train):
    from .models import RailLoad

    data = defaultdict(int)
    q = RailLoad.objects.filter(hop__train=train).exclude(state__in=("void", "held"))
    for slot, stats in RailSetAside.objects.filter(slot__train=train).values_list(
        "slot_id", "weights"
    ):
        for seq, kg in stats.items():
            data[slot, int(seq)] += Decimal(kg)
    for slot, first, last, weight, tare in q.values_list(
        "slot_id", "hop__first__seq", "hop__last__seq", "lot__weight", "lot__tare"
    ):
        for seq in range(first, last):
            data[slot, seq] += weight + tare
    return data


def sectors(stops, slots, loads=None, *, validate=False):
    if loads is None:
        loads = charged(stops[0].train_id)
    result = {}
    for s in stops[:-1]:
        row = [x for x in slots if on(x, s.seq) and x.state not in ("void", "missed", "replaced")]
        positions = {x.position for x in row}
        tare = sum(x.wagon.tare for x in row)
        cargo = sum(max(x.reserve, loads.get((x.pk, s.seq), 0)) for x in row)
        capacity = dict(
            positions=s.positions - len(row),
            gross=s.gross - tare - cargo,
            length=s.length - sum(x.wagon.length for x in row),
            tare=tare,
            cargo=cargo,
            used=positions,
        )
        if validate:
            ensure(len(row) == len(positions), f"{s.station.code} · 车序冲突。")
            for k, v in [("positions", "车数"), ("gross", "总重"), ("length", "长度")]:
                ensure(capacity[k] >= 0, f"{s.station.code} · {v}超出区段商业限额。")
        result[s.seq] = capacity
    return result


def vehicle(train, x, others):
    w = x.wagon
    a.ready(w, *period(x))
    ensure(
        w.gauge == train.gauge and set(w.categories) & set(train.categories),
        f"{w.serial} · 轨距或适用货类不符。",
    )
    ensure(x.reserve <= w.payload, f"{w.serial} · 预留载重超限。")
    ensure(connected(w, [*others, x]), f"{w.serial} · 车皮所在位置、时序或后续衔接不符。")


def dependencies(slots, train):
    remaining = other_work([x.wagon_id for x in slots], train)
    for x in slots:
        ensure(
            connected(x.wagon, remaining[x.wagon_id]), f"{x.wagon.serial} · 请先调整后续车皮接续。"
        )


def held_task(board, train):
    path = route(c.TRAINS, train.pk)
    if train.slots.filter(state__in=LIVE, wagon__held=True).exists():
        request_action(board.req, path, "rail-hold", train.service + " · 车皮停用，核实排车")
    else:
        resolve_action(board.req, path, "rail-hold", "已无停用车皮")


def remove(board, train, slots, reason):
    ensure(
        not TrainWagon.objects.filter(pk__in=[x.pk for x in slots])
        .exclude(loads__isnull=True)
        .filter(loads__state__in=("planned", "loaded", "moving"))
        .exists(),
        "请先撤回该车皮的配载。",
    )
    dependencies(slots, train)
    for x in slots:
        ensure(x.state == "planned", "只可撤回计划车皮。")
        revise(x, state="void", reason=reason)
        record_event(board.req, x, "unassign", x.wagon.serial, train=train.number, reason=reason)
    held_task(board, train)
    if not train.slots.filter(state__in=LIVE).exists():
        resolve_action(board.req, route(c.TRAINS, train.pk), "rail-connect", reason)


def change(board, train, d, cancel=False):
    from ..railnet.flow import guard_change

    guard_change(train)
    ensure(not train.hops.exclude(state="void").exists(), "已有承运安排，请先核实铁路委托和改配。")
    stops = calls(train)
    slots = lineup(train)
    start = d.get("first", 1)
    ensure(1 <= start <= len(stops), "请选择站序范围内的变更起点。")
    minutes = d.get("minutes", 0)
    original = [
        dict(
            station=s.station.number,
            start=s.start.isoformat(),
            end=s.end.isoformat(),
            cutoff=s.cutoff.isoformat() if s.cutoff else None,
        )
        for s in stops
    ]
    if cancel:
        remove(board, train, slots, d["evidence"])
        revise(train, state="void", reason=d["evidence"])
    else:
        ensure(minutes, "请填写非零调整分钟数。")
        shift = timedelta(minutes=minutes)
        for s in stops[start - 1 :]:
            for k in ("start", "end", "cutoff"):
                dt = getattr(s, k)
                if dt:
                    dt += shift
                    ensure(1900 <= dt.year <= 9998, "改点超出可登记的日期范围。")
                    setattr(s, k, dt)
        path_ready(train, stops)
        other = other_work([x.wagon_id for x in slots], train)
        for x in slots:
            x.first, x.last = stops[x.first.seq - 1], stops[x.last.seq - 1]
            vehicle(train, x, other[x.wagon_id])
        for s in stops[start - 1 :]:
            revise(s)
        revise(train, departs=stops[0].end, arrives=stops[-1].start)
    board.add(
        TrainChange,
        train=train,
        reference=d["reference"],
        actor=board.req.member,
        kind="cancel" if cancel else "shift",
        minutes=minutes,
        first=start,
        original=original,
        wagons=[x.wagon.serial for x in slots],
        evidence=d["evidence"],
    )

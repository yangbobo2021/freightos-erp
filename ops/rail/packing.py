# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Allocate complete lots over a path without consuming a reserved kilogram twice."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal

from ..boards.freight import canonical_digest, ensure
from ..planning import milli, optimize
from . import orders as o
from . import timetable as t
from .models import RailLoad, TrainWagon


class NoSpace(Exception):
    pass


@dataclass
class Space:
    slot: TrainWagon
    count: int
    weight: Decimal
    volume: Decimal
    credit: dict


@dataclass
class Hold:
    ride: object
    remaining: dict
    options: dict


def fixtures(train_ids):
    slots = defaultdict(list)
    use = defaultdict(list)
    for x in t.bookings(TrainWagon.objects.filter(train_id__in=train_ids, state__in=t.LIVE)):
        slots[x.train_id].append(x)
    occupied = (
        RailLoad.objects.filter(hop__train_id__in=train_ids)
        .exclude(state="void")
        .select_related("hop__first", "hop__last", "slot", "lot__order__shipment")
        .order_by("pk")
    )
    for item in occupied:
        use[item.slot_id].append(item)
    return slots, use


def passes(x, ride):
    if x.first.seq > ride.first.seq or x.last.seq < ride.last.seq:
        return False
    w = x.wagon
    start, end = t.period(x)
    return (
        w.state == "active"
        and w.owner.active
        and not w.held
        and w.start <= start
        and end <= min(w.end, w.inspection)
    )


def sharing(r, w, new, old):
    return (
        w.shared
        and r.pool
        and r.service in ("part", "box")
        and new.categories == old.categories
        and old.order.pool == r.pool
        and old.order.service == r.service
        and bool(new.box_id) == bool(old.box_id)
    )


def box_limit(w, existing, equipment):
    present = Counter(x.lot.order.shipment.equipment for x in existing)
    return max(
        (
            counts[equipment] - present[equipment]
            for pattern in w.patterns
            if present <= (counts := Counter(pattern))
        ),
        default=0,
    )


def berth(r, first_lot, x, ride, occupants):
    w = x.wagon
    boxes = o.boxed(r)
    share = sharing(r, w, first_lot, first_lot)
    volume = w.volume
    weight = w.payload
    places = 100000
    credit = {}
    for seq in ride.sectors:
        current = occupants[x.pk, seq]
        if current and any(not sharing(r, w, first_lot, n.lot) for n in current):
            return None
        if boxes:
            places = min(places, box_limit(w, current, r.shipment.equipment))
        occupied = sum(n.lot.gross for n in current)
        weight = min(weight, w.payload - occupied)
        volume = min(volume, w.volume - sum(n.lot.volume for n in current))
        credit[seq] = max(0, x.reserve - occupied)
    if not places or weight <= 0:
        return None
    return Space(x, places if share else 1, weight, volume, credit)


def hold(r, lot, ride, fixtures):
    slots, use = fixtures
    fleet = slots[ride.train.pk]
    occupants = defaultdict(list)
    weights = defaultdict(int)
    for x in fleet:
        if x.wagon.held or not x.wagon.owner.active:
            raise NoSpace("held")
        for item in use[x.pk]:
            for i in range(item.hop.first.seq, item.hop.last.seq):
                if i in ride.sectors and ("train" in (item.lot.order.service, r.service)):
                    raise NoSpace("block")
                occupants[x.pk, i].append(item)
                weights[x.pk, i] += item.lot.gross
    free = t.sectors(ride.train.stops, fleet, weights, validate=True)
    options = {}
    for x in fleet:
        if passes(x, ride):
            position = berth(r, lot, x, ride, occupants)
            if position:
                options[x.pk] = position
    return Hold(ride, free, options)


def fits(lot, space):
    wagon = space.slot.wagon
    if not lot.box_id:
        if lot.volume > space.volume or (not lot.volume and wagon.volume):
            return False
    return (
        wagon.kind == lot.kind
        and set(lot.categories).issubset(wagon.categories)
        and lot.gross <= space.weight
    )


def may_reload(r, ride):
    return r.reload and "transfer" in ride.first.station.services


def sector_caps(model, space, rows):
    from ortools.sat.python import cp_model

    used = []
    expressions = []
    for idx, assignments in rows.items():
        room = space.options[idx]
        kg = sum(v * milli(x.gross) for x, v in assignments)
        model.add(sum(v for x, v in assignments) <= room.count)
        model.add(kg <= milli(room.weight))
        if not assignments[0][0].box_id:
            model.add(sum(v * milli(x.volume) for x, v in assignments) <= milli(room.volume))
        occupied = model.new_bool_var("")
        model.add_max_equality(occupied, [v for x, v in assignments])
        used.append(occupied)
        expressions.append((kg, room))
    seen = set()
    for i in space.ride.sectors:
        credits = tuple(milli(room.credit[i]) for kg, room in expressions)
        key = (credits, milli(space.remaining[i]["gross"]))
        if key in seen:
            continue
        seen.add(key)
        debits = []
        for (kg, room), reserve in zip(expressions, credits, strict=True):
            if not reserve:
                debits.append(kg)
            elif reserve < milli(room.weight):
                delta = model.new_int_var(0, milli(room.weight) - reserve, "")
                model.add_max_equality(delta, [0, kg - reserve])
                debits.append(delta)
        if debits:
            model.add(cp_model.LinearExpr.sum(debits) <= key[1])
    return used


def solve(r, lots, holds, limit):
    from ortools.sat.python import cp_model

    model = cp_model.CpModel()
    changes = []
    touched = []
    by_hop = []
    previous = {}
    arcs = 0
    for n, space in enumerate(holds):
        options = {}
        groups = defaultdict(list)
        for lot in lots:
            moves = {}
            for slot, room in space.options.items():
                if fits(lot, room):
                    use = model.new_bool_var("")
                    groups[slot].append((lot, use))
                    moves[room.slot.wagon_id] = (use, slot)
            if not moves:
                raise NoSpace("slot")
            arcs += len(moves)
            if arcs > 36000:
                raise NoSpace("large")
            model.add_exactly_one(use for use, slot in moves.values())
            options[lot.pk] = moves
            if n:
                change = model.new_bool_var("")
                if not may_reload(r, space.ride):
                    model.add(change == 0)
                changes.append(change)
                for wagon, (use, _) in previous[lot.pk].items():
                    target = moves.get(wagon, (0, 0))[0]
                    model.add(use <= target + change)
        touched.extend(sector_caps(model, space, groups))
        by_hop.append(options)
        previous = options
    model.minimize((len(touched) + 1) * sum(changes) + sum(touched))
    solver, status = optimize(model, limit=limit, effort=0.55)
    if not solver:
        raise NoSpace(status)
    result = [
        [
            next(slot for use, slot in options[lot.pk].values() if solver.boolean_value(use))
            for lot in lots
        ]
        for options in by_hop
    ]
    return result, status


def check(r, lots, holds, solution):
    """Reconcile commercial constraints independently from the optimisation model."""
    previous = {}
    summary = []
    fingerprint = []
    for segment, selected in zip(holds, solution, strict=True):
        leg = segment.ride
        train = leg.train
        buckets = defaultdict(list)
        assignments = []
        for x, idx in zip(lots, selected, strict=True):
            room = segment.options.get(idx)
            ensure(room and fits(x, room), "批次或车皮已不符合配载条件。")
            slot = room.slot
            transfer = "start"
            if x.pk in previous:
                transfer = "stay" if slot.wagon_id == previous[x.pk] else "reload"
                ensure(transfer == "stay" or may_reload(r, leg), "换装未获准。")
            previous[x.pk] = slot.wagon_id
            assignments.append(dict(lot=x.pk, slot=idx, transfer=transfer))
            buckets[idx].append(x)
            fingerprint.append(
                [slot.pk, slot.version, slot.wagon.version, slot.wagon.owner.version]
            )
        debit = defaultdict(int)
        for idx, group in buckets.items():
            room = segment.options[idx]
            ensure(len(group) <= room.count, "同装或箱位组合不符。")
            gross = sum(x.gross for x in group)
            ensure(gross <= room.weight, "车皮载重不足。")
            ensure(o.boxed(r) or sum(x.volume for x in group) <= room.volume, "车皮容积不足。")
            ensure(
                all(not r.pool or x.categories == group[0].categories for x in group),
                "不允许混装。",
            )
            for seq in leg.sectors:
                debit[seq] += max(0, gross - room.credit[seq])
        after = min(segment.remaining[i]["gross"] - debit[i] for i in leg.sectors)
        ensure(after >= 0, "区段总量超限。")
        fingerprint.append(
            [train.pk, train.version, train.carrier.version, leg.first.version, leg.last.version]
        )
        summary.append(dict(minimum=str(after), assignments=assignments))
    return summary, canonical_digest(fingerprint, summary)

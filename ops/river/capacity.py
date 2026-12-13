# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Section inventory with separate turnover at load and discharge calls."""

from collections import defaultdict
from dataclasses import dataclass

from ..boards.freight import canonical_digest
from . import common as c
from .models import RiverLoad


def measured(obj):
    return tuple(getattr(obj, k) for k in c.MEASURES)


def demand(lot):
    return lot.gross, 0 if lot.code else lot.volume, lot.teu, int(lot.powered)


def subtract(a, b):
    return tuple(x - y for x, y in zip(a, b, strict=True))


def minimum(rows):
    return tuple(map(min, zip(*rows, strict=True)))


def handling(lots):
    return sum(bool(x.code) for x in lots), sum(x.gross for x in lots if not x.code)


def occupation(runs):
    loads = (
        RiverLoad.objects.filter(hop__run__in=runs, active=True)
        .select_related("lot__order", "vessel", "hop__first", "hop__last")
        .order_by("pk")
    )
    by_run = defaultdict(list)
    for x in loads:
        by_run[x.hop.run_id].append(x)
    return by_run


class Ledger:
    def __init__(self, run, calls, boats, occupied):
        self.run = run
        self.calls = calls
        self.boats = boats
        self.limits = {0: measured(run.formation), **{v.pk: measured(v) for v in boats}}
        self.remaining = {(v, x.seq): cap for v, cap in self.limits.items() for x in calls[:-1]}
        self.turnover = {x.pk: (x.moves, x.loose) for x in calls}
        for x in occupied:
            board, land = x.hop.first, x.hop.last
            size = demand(x.lot)
            for visit in (board, land):
                self.turnover[visit.pk] = subtract(self.turnover[visit.pk], handling([x.lot]))
            for i in range(board.seq, land.seq):
                for key in ((0, i), (x.vessel_id, i)):
                    self.remaining[key] = subtract(self.remaining[key], size)
        self.fingerprint = canonical_digest(
            run.pk,
            run.version,
            run.formation.version,
            [[v.pk, v.version] for v in boats],
            [[x.pk, x.version, x.window.version, x.terminal.version, x.visit] for x in calls],
            [[x.pk, x.version, x.vessel_id, x.lot_id] for x in occupied],
        )

    def through(self, vessel, first, last):
        return minimum([self.remaining[vessel, i] for i in range(first.seq, last.seq)])


@dataclass(frozen=True)
class Layout:
    placement: tuple
    spare: tuple
    key: str


def assign(ledger, first, last, lots, service):
    turn = handling(lots)
    if any(min(subtract(ledger.turnover[x.pk], turn)) < 0 for x in (first, last)):
        return None, "handling"
    need = {x.pk: demand(x) for x in lots}
    contract = ledger.through(0, first, last)
    spare = subtract(contract, tuple(map(sum, zip(*need.values(), strict=True))))
    if min(spare) < 0:
        return None, "contract"
    rooms = {v.pk: ledger.through(v.pk, first, last) for v in ledger.boats}
    eligible = {
        x.pk: [
            v
            for v in ledger.boats
            if service in v.services
            and set(x.categories) <= set(v.categories)
            and min(subtract(rooms[v.pk], need[x.pk])) >= 0
        ]
        for x in lots
    }
    if not all(eligible.values()):
        return None, "vessel"
    queue = sorted(lots, key=lambda x: (len(eligible[x.pk]), -x.gross, -x.teu, x.pk))
    # Iterative search so that a large order never depends on recursion depth.
    stack = []
    index = 0
    visits = 0
    chosen = []
    while index < len(queue):
        if visits >= 12000:
            return None, "limited"
        lot = queue[index]
        size = need[lot.pk]
        if len(stack) <= index:
            choices = []
            seen = set()
            for v in eligible[lot.pk]:
                before = rooms[v.pk]
                after = subtract(before, size)
                if min(after) < 0:
                    continue
                key = (before, tuple(sorted(v.services)), tuple(sorted(v.categories)))
                if key in seen:
                    continue
                seen.add(key)
                choices.append((after, v.pk, v, before))
            stack.append(sorted(choices, reverse=True))
        if not stack[index]:
            stack.pop()
            if not chosen:
                return None, "vessel"
            _, v, before = chosen.pop()
            rooms[v.pk] = before
            index -= 1
            continue
        after, _, v, before = stack[index].pop()
        visits += 1
        rooms[v.pk] = after
        chosen.append((lot, v, before))
        index += 1
    allocation = tuple((x, v) for x, v, _ in chosen)
    return Layout(
        allocation,
        spare,
        canonical_digest(
            ledger.fingerprint, first.pk, last.pk, [(x.pk, v.pk) for x, v in allocation]
        ),
    ), ""

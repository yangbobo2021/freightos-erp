# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Coordinate unflown routes without anticipating another booking's release."""

from collections import defaultdict
from dataclasses import dataclass

from ..planning import milli, optimize
from ..quantities import DIMENSIONS, Amount

MAX_BOOKINGS = 24
MAX_ROUTES = 32


@dataclass(frozen=True)
class Route:
    flights: tuple[int, ...]
    additional: tuple[int, ...]
    load: Amount
    on_time: bool
    end: int  # Minutes from the beginning of the review window.
    changes: int


def weights(routes, priority):
    """All policies maximize covered bookings. Lower-level scores cannot outweigh one win."""
    largest = max((r.end for paths in routes.values() for r in paths), default=0)
    n = len(routes)
    timing = n * largest + 1
    edits = n * 4 + 1

    def utility(r):
        time = largest - r.end
        stayed = 4 - r.changes
        if priority == "arrival":
            return edits * timing + time * edits + stayed
        if priority == "continuity":
            return edits * timing + stayed * timing + time
        return edits * timing * (n + 1 + int(r.on_time)) + time * edits + stayed

    return utility


def capacity_for(routes, selected):
    used = defaultdict(Amount)
    for pk, ix in selected.items():
        route = routes[pk][ix]
        for leg in route.additional:
            used[leg] += route.load
    return used


def allocate(routes, free, priority):
    """Pick at most one whole itinerary per booking, in exact stored quantities."""
    from ortools.sat.python import cp_model

    model = cp_model.CpModel()
    value = weights(routes, priority)
    objective = []
    consumption = defaultdict(list)
    variables = {}
    for pk, candidates in routes.items():
        own = []
        for idx, r in enumerate(candidates):
            active = model.new_bool_var(f"booking{pk}_path{idx}")
            variables[pk, idx] = active
            own.append(active)
            objective.append(value(r) * active)
            for leg in r.additional:
                consumption[leg].append((active, r.load))
        if own:
            model.add_at_most_one(own)
    if not variables:
        return {}, "optimal"
    for leg, terms in consumption.items():
        for k in DIMENSIONS:

            def size(q, k=k):
                return q.pieces if k == "pieces" else milli(getattr(q, k))

            model.add(sum(x * size(q) for x, q in terms) <= size(free[leg]))
    model.maximize(sum(objective))
    solver, status = optimize(model, limit=2.0, effort=0.75)
    if solver is None:
        return {}, status
    selected = {pk: i for (pk, i), x in variables.items() if solver.boolean_value(x)}
    return selected, status

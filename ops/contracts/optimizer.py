# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Whole-shipment routing. A protected unit only competes once its owner has used it."""

from collections import Counter, defaultdict
from decimal import Decimal
from time import monotonic

from ..access import Conflict
from ..boards.freight import amount_text as fmt
from ..boards.freight import ensure
from ..money import digits, formatted
from ..planning import milli, optimize
from .space import ZERO

ALGORITHM = "portfold/contract-choice-2"
ORDERS = {
    "cost": ("cost", "speed"),
    "speed": ("speed", "cost"),
    "reliability": ("unknown", "risk", "cost", "speed"),
}


def eligible(row):
    return [o for o in row["options"] if not o["reasons"]]


def demand(o):
    return Decimal(o["projection"]["amount"])


def objectives(row, o, scale):
    risk = o["history"]["risk"]
    return dict(
        priority=-int(row["priority"]),
        count=-1,
        cost=int(Decimal(o["buy"]) * scale),
        speed=o["projection"]["days"],
        unknown=int(risk is None),
        risk=int(Decimal(str(risk or 0)) * 10),
    )


def available(q, balances, totals):
    b = balances[q.pool_id]
    extra = sum(max(ZERO, totals[i] - reserved) for i, reserved in b.reserved.items())
    reserved_left = max(ZERO, b.reserved[q.pk] - totals[q.pk])
    return min(
        q.ceiling - b.used.get(q.pk, ZERO) - totals[q.pk],
        b.free - b.protected - extra + reserved_left,
    )


def solve(rows, quotas, balances, strategy, currency):
    from ortools.sat.python import cp_model

    model = cp_model.CpModel()
    picks = {}
    amounts = defaultdict(list)
    costs = defaultdict(list)
    scale = 10 ** digits(currency)
    max_cost = 0
    for row in rows:
        if row["skip"]:
            continue
        variables = []
        for o in eligible(row):
            q = o["id"]
            x = model.new_bool_var(f"{row['id']}_{q}")
            variables.append(x)
            picks[row["id"], q] = x
            amounts[q].append(milli(demand(o)) * x)
            weights = objectives(row, o, scale)
            max_cost += weights["cost"]
            for k, v in weights.items():
                if v:
                    costs[k].append(v * x)
        if pin := row["pin"]:
            ensure((row["id"], pin) in picks, "指定协议已不适用，请重新选择或取消指定。")
            model.add(picks[row["id"], pin] == 1)
        if variables:
            model.add_at_most_one(variables)
    if not picks:
        return {}, "empty", []
    ensure(max_cost < 2**61, "采购总额超出排程范围，请拆分批次。")
    unprotected = defaultdict(list)
    for key, demand_terms in amounts.items():
        q = quotas[key]
        b = balances[q.pool_id]
        space = milli(b.available(q))
        booked = sum(demand_terms)
        model.add(booked <= space)
        # Sufficient and necessary for any prefix of the selected jobs, since all
        # increments are positive. Untouched customers keep their full protection.
        excess = model.new_int_var(0, space, f"common_{key}")
        model.add(excess >= booked - milli(b.reserved[key]))
        unprotected[q.pool_id].append(excess)
    for pool, terms in unprotected.items():
        b = balances[pool]
        model.add(sum(terms) <= milli(b.free - b.protected))

    best = None
    proved = []
    end = monotonic() + 4.0
    for kind in ("priority", "count", *ORDERS[strategy]):
        if not costs[kind]:
            continue
        expr = sum(costs[kind])
        model.minimize(expr)
        remaining = end - monotonic()
        if remaining <= 0:
            return best or {}, "feasible" if best is not None else "timeout", proved
        solver, status = optimize(model, limit=remaining, effort=0.40)
        ensure(status != "infeasible", "指定的协议合计超过可用运力，请调整后重新计算。")
        if solver is None:
            return best or {}, "feasible" if best is not None else "timeout", proved
        best = {j: q for (j, q), x in picks.items() if solver.value(x)}
        if status != "optimal":
            return best, status, proved
        proved.append(kind)
        model.add(expr == solver.value(expr))
    return best or {}, "optimal", proved


def validate(rows, selection, quotas, balances):
    # Replay the signed picks without trusting the solver or requiring a second
    # run to choose the same optimum among ties. All fresh facts are hashed too.
    totals = Counter()
    chosen = {}
    for row in rows:
        j = row["id"]
        key = selection.get(j)
        if row["pin"] and row["pin"] != key:
            raise Conflict()
        if key is None:
            continue
        o = next((o for o in eligible(row) if o["id"] == key), None)
        if not o or row["skip"] or demand(o) > available(quotas[key], balances, totals):
            raise Conflict("协议、交期或可用运力有变化，请重新计算。")
        totals[key] += demand(o)
        chosen[j] = o
    if set(chosen) != set(selection):
        raise Conflict()
    return totals, chosen


def explain(rows, selection, quotas, balances, status, currency):
    totals, chosen = validate(rows, selection, quotas, balances)
    count = Counter()
    for row in rows:
        j = row["id"]
        best = chosen.get(j)
        options = eligible(row)
        row["choice"] = selection.get(j)
        row["status"] = (
            "skip"
            if row["skip"]
            else "pin"
            if row["pin"]
            else "assigned"
            if best
            else "none"
            if not row["options"]
            else "blocked"
            if not options
            else "contested"
            if status == "optimal"
            else "unresolved"
        )
        count[row["status"]] += 1
        without = totals.copy()
        if best:
            lowest = min(
                options, key=lambda o: (Decimal(o["buy"]), o["projection"]["days"], o["id"])
            )
            if Decimal(lowest["buy"]) < Decimal(best["buy"]):
                row["cheaper"] = lowest["id"]
            without[best["id"]] -= demand(best)
        for o in options:
            q = quotas[o["id"]]
            o["joint_remaining"] = fmt(available(q, balances, totals))
            o["shortfall"] = fmt(max(ZERO, demand(o) - available(q, balances, without)))
            if o["shortfall"] != "0":
                o["competing"] = [
                    other["number"]
                    for other in rows
                    if other["id"] != j
                    and other["id"] in chosen
                    and chosen[other["id"]]["pool"] == o["pool"]
                ]
            if best:
                o["difference"] = formatted(Decimal(o["buy"]) - Decimal(best["buy"]), currency)
                o["days_difference"] = o["projection"]["days"] - best["projection"]["days"]
    pools = []
    for k, b in balances.items():
        if not (added := sum(totals[i] for i in b.reserved)):
            continue
        protected = sum(max(ZERO, v - totals[i]) for i, v in b.reserved.items())
        pools.append(
            dict(
                id=k,
                number=b.pool.number,
                reference=b.pool.reference,
                carrier=b.pool.carrier,
                measure=b.pool.measure,
                free=fmt(b.free),
                amount=fmt(added),
                protected=fmt(protected),
                after=fmt(b.free - added),
                shared=fmt(b.free - added - protected),
            )
        )
    return dict(
        count=len(chosen),
        requested=len(rows),
        priority=sum(row["priority"] for row in rows if row["id"] in chosen),
        statuses=dict(count),
        pools=pools,
        buy=formatted(sum((Decimal(o["buy"]) for o in chosen.values()), ZERO), currency),
        unknown=sum(o["history"]["risk"] is None for o in chosen.values()),
        days=sum(o["projection"]["days"] for o in chosen.values()),
    )

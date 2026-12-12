# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Forecast only from reported weeks. Reconcile open orders and receipts at the stock cutoff."""

from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal

from django.utils import timezone

from ..access import Conflict
from ..boards.freight import amount_text as fmt
from ..boards.freight import digest, ensure, rounded
from .catalog import check_units
from .models import OrderLine, TradeOrder
from .service import balance

ZERO = Decimal(0)
METHODS = {
    "last": "最近实销|Last observation",
    "mean": "四期均值|Four-week mean",
    "weighted": "近期加权|Weighted mean",
    "manual": "人工预测|Manual projection",
}


def cycle(values, method):
    if not values:
        return ZERO
    if method == "last":
        return values[-1]
    tail = values[-4:]
    weights = list(range(1, len(tail) + 1)) if method == "weighted" else [1] * len(tail)
    return sum(x * k for x, k in zip(tail, weights, strict=True)) / sum(weights)


def estimate(history, serial):
    """Select a constant weekly baseline on rolling one-step absolute error."""
    points = [Decimal(w["sold"]) for w in reversed(history) if w["sold"] is not None]
    n = len(points)
    if not points:
        return {"model": "manual", "forecast": "0", "n": 0, "mae": {}}
    scores = {}
    if n >= 4:
        for method in ("mean", "weighted", "last"):
            errors = [abs(cycle(points[:i], method) - points[i]) for i in range(2, n)]
            scores[method] = sum(errors) / len(errors)
    best = min(scores, key=scores.get) if scores else "weighted"
    baseline = rounded(cycle(points, best), 0 if serial else 3)
    return {
        "model": best,
        "forecast": fmt(baseline),
        "n": n,
        "mae": {k: fmt(rounded(v)) for k, v in scores.items()},
    }


def history(r, asof):
    readings = {
        s.end: s
        for s in r.signals.filter(current=True, end__lte=asof, end__gte=asof - timedelta(weeks=15))
    }
    periods = []
    for i in range(16):
        week = asof - timedelta(weeks=i)
        row = readings.get(week)
        periods.append(
            dict(
                end=week.isoformat(),
                sold=fmt(row.sold) if row else None,
                source=row.source if row else "",
                id=row.pk if row else None,
            )
        )
    return periods


def open_lines(r, asof):
    q = TradeOrder.objects.filter(owner=r.product.owner, channel=r.channel, workspace=r.workspace)
    pending = q.filter(revisions__state="pending").prefetch_related("revisions")
    alerts = []
    revising = set()
    for order in pending:
        revising.add(order.pk)
        for rev in order.revisions.all():
            if rev.state == "pending" and any(row["product"] == r.product_id for row in rev.items):
                alerts.append(order.number)
    lines = (
        OrderLine.objects.filter(
            order__in=q.filter(state__in=["part", "confirmed", "fulfilled"]),
            product=r.product,
            state="active",
        )
        .select_related("order")
        .prefetch_related("allocations__dispatch__shipment__milestones", "demands__order")
        .order_by("order__due", "pk")
    )
    commitments = []
    for line in lines:
        outstanding = line.quantity
        for part in line.allocations.all():
            if part.dispatch.state == "delivered":
                receipts = part.dispatch.shipment.milestones.all()
                if any(m.stage == "delivered" and m.occurred_on <= asof for m in receipts):
                    outstanding -= part.actual
        for demand in line.demands.all():
            if demand.order.delivered_on and demand.order.delivered_on <= asof:
                outstanding -= demand.quantity
        if outstanding <= 0:
            continue
        order = line.order
        if order.pk in revising and order.number not in alerts:
            alerts.append(order.number)
        reserved, loaded, delivered = balance(line)
        commitments.append(
            dict(
                pk=order.pk,
                number=order.number,
                line=line.line,
                version=order.version,
                kind=order.kind,
                due=str(order.due),
                remaining=fmt(outstanding),
                reserved=fmt(reserved),
                loaded=fmt(loaded - delivered),
            )
        )
    return commitments, sorted(set(alerts))


def stock(r):
    return r.readings.order_by("-day", "-id").first()


def basis(r):
    reading = stock(r)
    ensure(reading, "请先提供渠道库存。")
    asof = reading.day
    history_rows = history(r, asof)
    future, pending = open_lines(r, asof)
    available = reading.stock - reading.external - reading.held
    end = asof + timedelta(weeks=r.horizon)
    promised = sum(
        (
            Decimal(c["remaining"])
            for c in future
            if c["kind"] == "sale" and date.fromisoformat(c["due"]) <= end
        ),
        ZERO,
    )
    atp = max(ZERO, available - promised - r.minimum)
    return dict(
        reading=reading.pk,
        asof=str(asof),
        source=reading.source,
        stock=fmt(reading.stock),
        external=fmt(reading.external),
        held=fmt(reading.held),
        available=fmt(available),
        promised=fmt(promised),
        atp=fmt(atp),
        product=r.product.version,
        party=r.seller.version,
        owner=r.product.owner.version,
        history=history_rows,
        estimate=estimate(history_rows, r.product.tracking == "serial"),
        commitments=future,
        pending=pending,
    )


def fingerprint(b):
    # Allocations redistribute the same unfulfilled promise. Only re-plan on material changes.
    return digest(
        {
            **b,
            "commitments": [
                {k: v for k, v in c.items() if k not in ("version", "reserved", "loaded")}
                for c in b["commitments"]
            ],
        }
    )


def fresh(r, v, current=None):
    return (
        not v.basis["pending"]
        and fingerprint(current or basis(r)) == v.digest
        and 0 <= (timezone.localdate() - date.fromisoformat(v.basis["asof"])).days < 7
    )


def require_current(r, v):
    if not fresh(r, v):
        raise Conflict("订单或预测依据已更新、待确定或已超期，请核对后重新协商。")


def plan_live(r):
    ensure(
        r.product.state == "active" and r.seller.active and r.product.owner.active,
        "商品或参与方已停用。",
    )


def project(r, b, edits=None):
    """Project most conservative demand of orders and forecast, with limited weekly supply."""
    origin = date.fromisoformat(b["asof"])
    opening = Decimal(b["available"])
    report = []
    by_date = {str(x["due"]): x for x in edits or []}
    if edits is not None:
        ensure(len(edits) == r.horizon == len(by_date), "请逐期提供完整计划，日期不可重复。")
    minimum_due = timezone.localdate() + timedelta(days=r.lead)
    for i in range(r.horizon):
        due = origin + timedelta(weeks=i + 1)
        interval = [
            c
            for c in b["commitments"]
            if c["due"] <= str(due) and (i == 0 or c["due"] > str(due - timedelta(weeks=1)))
        ]

        def subtotal(kind):
            return sum((Decimal(c["remaining"]) for c in interval if c["kind"] == kind), ZERO)

        purchases, sales = subtotal("purchase"), subtotal("sale")
        adjusted = by_date.get(str(due))
        if edits is not None:
            ensure(adjusted, "计划日期发生改变，请重新核对。")
        demand = adjusted["demand"] if adjusted else Decimal(b["estimate"]["forecast"])
        check_units(r.product, demand)
        used = max(sales, demand)
        before = opening + purchases - used
        pack = r.product.multiple
        allowed = due >= minimum_due
        target = (
            ((r.maximum - before) / pack).to_integral_value(rounding=ROUND_CEILING) * pack
            if before < r.minimum
            else ZERO
        )
        recommended = min(r.capacity, target) if allowed else ZERO
        supply = adjusted["supply"] if adjusted else recommended
        ensure(
            supply <= r.capacity and supply % pack == 0, "补货量需为整包装且不超过每期约定供货量。"
        )
        ensure(allowed or not supply, "供货日期早于最短提前期，请重新排期。")
        ending = before + supply
        report.append(
            dict(
                due=str(due),
                opening=fmt(opening),
                incoming=fmt(purchases),
                orders=fmt(sales),
                demand=fmt(demand),
                used=fmt(used),
                need=fmt(target),
                suggested=fmt(recommended),
                supply=fmt(supply),
                ending=fmt(ending),
                gap=fmt(max(ZERO, r.minimum - ending)),
                excess=fmt(max(ZERO, ending - r.maximum)),
                eligible=allowed,
            )
        )
        opening = ending
    return report


def inputs(rows):
    return [{k: row[k] for k in ("due", "demand", "supply")} for row in rows]

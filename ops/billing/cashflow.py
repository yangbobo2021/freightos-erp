# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Project open cash requirements, allocating each invoice balance at most once."""

import json
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256

from django.utils import timezone
from rest_framework import serializers

from ..models import CURRENCIES
from ..money import formatted
from .cash_history import LOOKBACK, MIN_SAMPLE, MIN_SETTLED, estimator
from .collection import Action, open_items, receipts, result
from .models import FundsOrder, ReservedPayment

BANDS = ("window", "later", "unknown", "held")
ZERO = Decimal(0)


class Scope(serializers.Serializer):
    days = serializers.ChoiceField(choices=(7, 14, 30, 60, 90), default=30)
    basis = serializers.ChoiceField(choices=("terms", "history"), default="history")
    currency = serializers.ChoiceField(choices=CURRENCIES, required=False)
    q = serializers.CharField(max_length=160, required=False, allow_blank=True)


def criteria(data):
    form = Scope(data=data)
    form.is_valid(raise_exception=True)
    return form.validated_data


def running_promises(ws, filters, groups):
    latest = list(Action.objects.filter(workspace=ws, kind="promise", stop_at=None, **filters))
    bank = receipts(ws, latest)
    out = {}
    for a in latest:
        key = ("AR", a.party, a.currency)
        if key not in groups:
            continue
        items = [dict(id=c.pk, amount=balance, held=held) for c, balance, held in groups[key]]
        p = result(a, items, bank)
        if p["state"] in ("expected", "part", "missed", "reconcile"):
            out[key] = (a, p["state"], Decimal(p["remaining"]), set(a.snapshot["ids"]))
    return out


def lines(ws, day, through, d):
    filters = {}
    if d.get("currency"):
        filters["currency"] = d["currency"]
    if d.get("q"):
        filters["party__icontains"] = d["q"]
    groups = defaultdict(list)
    for side in ("AR", "AP"):
        for c, balance, hold in open_items(ws, side, **filters):
            if balance > 0:
                groups[(side, c.party, c.currency)].append((c, balance, hold))
    projected = estimator(ws, day, filters) if d["basis"] == "history" and groups else None
    promises = running_promises(ws, filters, groups)
    reserved = {
        r.charge_id: r
        for r in ReservedPayment.objects.filter(
            workspace=ws, active=True, **{"order__" + k: v for k, v in filters.items()}
        ).select_related("order")
    }

    def cash(
        base, value, method, *, scheduled=None, planned=None, order=None, promise=None, sample=None
    ):
        band = (
            "held"
            if method == "hold"
            else "unknown"
            if not scheduled
            else "later"
            if scheduled > through
            else "window"
        )
        return dict(
            **base,
            band=band,
            method=method,
            amount=formatted(value, base["currency"]),
            scheduled=str(scheduled) if scheduled else None,
            planned=str(planned) if planned else None,
            order=order.pk if order else None,
            order_number=order.number if order else "",
            promise=promise.pk if promise else None,
            promise_number=promise.number if promise else "",
            sample=sample,
        )

    def fund(base, o, value, stale=False):
        method = (
            "check"
            if stale
            else "pending"
            if o.state == "review"
            else "expired"
            if o.planned_on < day
            else o.kind
        )
        scheduled = o.planned_on if method == o.kind else None
        return cash(base, value, method, scheduled=scheduled, planned=o.planned_on, order=o)

    for key, items in groups.items():
        a, state, promised, ids = promises.get(key, (None, None, ZERO, set()))
        for c, value, hold in items:
            bill = next(iter(c.current_bill), None)
            base = dict(
                direction=c.direction,
                party=c.party,
                currency=c.currency,
                charge=c.pk,
                number=c.number,
                item=c.item,
                invoice=c.invoice,
                due=str(c.due_on),
                bill=bill.bill_id if bill else None,
                shipment=c.shipment_id,
                job=c.shipment.number if c.shipment_id else "",
            )
            if hold:
                yield cash(base, value, "hold")
                continue
            if c.pk in reserved:
                r = reserved[c.pk]
                n = min(value, r.amount)
                stale = (
                    value != r.open_amount
                    or c.version != r.charge_version
                    or r.order.state not in ("approved", "review")
                )
                yield fund(base, r.order, n, stale)
                value -= n
            if value and promised and c.pk in ids:
                # Oldest due items first is a planning convention, not a posted settlement.
                n = min(value, promised)
                method = (
                    "check"
                    if state == "reconcile"
                    else "missed"
                    if state == "missed"
                    else "promise"
                )
                yield cash(
                    base,
                    n,
                    method,
                    scheduled=a.pay_by if method == "promise" else None,
                    planned=a.pay_by,
                    promise=a,
                )
                promised -= n
                value -= n
            if not value:
                continue
            sample = None
            method = "terms" if c.due_on >= day else "overdue"
            when = c.due_on if c.due_on >= day else None
            if projected:
                sample = projected(key, max(0, (day - c.due_on).days))
                if sample["median"] is not None:
                    # Very distant open dates should remain outside the horizon.
                    delay = min(sample["median"], (date.max - c.due_on).days)
                    when = c.due_on + timedelta(days=delay)
                    method = "history"
            yield cash(base, value, method, scheduled=when, sample=sample)

    orders = FundsOrder.objects.filter(
        workspace=ws, state__in=("review", "approved"), kind__in=("advance", "refund"), **filters
    )
    for o in orders.select_related("shipment"):
        base = dict(
            direction=o.direction,
            party=o.party,
            currency=o.currency,
            charge=None,
            number=o.number,
            item=o.kind,
            invoice="",
            due=None,
            bill=None,
            shipment=o.shipment_id,
            job=o.shipment.number if o.shipment else "",
        )
        yield fund(base, o, o.amount)


def bucket():
    return dict(AR=ZERO, AP=ZERO, net=ZERO, count=0)


def summarize(rows):
    groups = defaultdict(
        lambda: dict(buckets={b: bucket() for b in BANDS}, daily=defaultdict(bucket))
    )
    for item in rows:
        total = groups[item["currency"]]
        targets = [total["buckets"][item["band"]]]
        if item["band"] == "window":
            targets.append(total["daily"][item["scheduled"]])
        for k in targets:
            k[item["direction"]] += Decimal(item["amount"])
            k["net"] = k["AR"] - k["AP"]
            k["count"] += 1
    out = []
    for code, g in sorted(groups.items()):

        def show(v, code=code):
            return {k: formatted(n, code) if k != "count" else n for k, n in v.items()}

        net = ZERO
        daily = []
        for dt, v in sorted(g["daily"].items()):
            net += v["net"]
            daily.append(dict(date=dt, **show(v), cumulative=formatted(net, code)))
        out.append(
            dict(currency=code, buckets={k: show(v) for k, v in g["buckets"].items()}, daily=daily)
        )
    return out


def forecast(ws, d):
    day = timezone.localdate()
    end = day + timedelta(days=d["days"] - 1)
    rows = sorted(
        lines(ws, day, end, d),
        key=lambda x: (
            x["currency"],
            BANDS.index(x["band"]),
            x["scheduled"] or x["planned"] or "",
            x["party"],
            x["direction"],
            x["number"],
            x["method"],
        ),
    )
    data = dict(
        office=ws.name,
        zone=ws.time_zone,
        as_of=str(day),
        through=str(end),
        scope=d,
        method="cash/1",
        lookback=LOOKBACK,
        min_sample=MIN_SAMPLE,
        min_settled=MIN_SETTLED,
        totals=summarize(rows),
        results=rows,
    )
    digest = sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return dict(data, digest=digest)

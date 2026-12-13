# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Conditional time to cash settlement from one office's maturing invoices."""

from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal
from functools import lru_cache

from django.db.models import Exists, OuterRef, Prefetch

from ..charge_sources import origin, with_sources
from ..models import Charge, Payment
from .models import AccountEntry

LOOKBACK = 365
MIN_SAMPLE = 8
MIN_SETTLED = 4


def samples(ws, day, filters):
    # Count a common invoice and maturity date once, not once per freight charge.
    q = Charge.objects.filter(
        workspace=ws,
        due_on__gte=day - timedelta(days=LOOKBACK),
        due_on__lt=day,
        state__in=("invoiced", "paid"),
        **filters,
    )
    adjustments = AccountEntry.objects.filter(charge_id=OuterRef("pk")).exclude(
        event__in=("invoice", "payment", "reversal")
    )
    q = q.annotate(adjusted=Exists(adjustments))
    live = Payment.objects.filter(workspace=ws, reversed_reason="").select_related(
        "remittance__funds_move"
    )
    invoices = {}
    excluded = set()
    for c in (
        with_sources(q, ws)
        .prefetch_related(Prefetch("payments", live, to_attr="live"))
        .iterator(chunk_size=300)
    ):
        key = (c.direction, c.party, c.currency)
        invoice = (key, c.invoice, c.due_on)
        if (
            c.adjusted
            or (origin(c) or {}).get("held")
            or any(
                getattr(getattr(p.remittance, "funds_move", None), "kind", "") == "offset"
                for p in c.live
            )
        ):
            excluded.add(invoice)
            continue
        seen = invoices.setdefault(invoice, [True, c.due_on])
        if not c.live or sum(p.amount for p in c.live) != c.amount:
            seen[0] = False
        else:
            seen[1] = max(seen[1], max(p.paid_on for p in c.live))
    grouped = defaultdict(Counter)
    for invoice, (paid, finish) in invoices.items():
        if invoice not in excluded:
            key, _, due = invoice
            grouped[key][((finish if paid else day) - due).days, paid] += 1
    return grouped


def conditional(histogram, age):
    # Product-limit estimate conditional on the invoice still being open at age.
    exits = defaultdict(int)
    cash = defaultdict(int)
    for (delay, paid), n in histogram.items():
        if delay < age:
            continue
        exits[delay] += n
        if paid:
            cash[delay] += n
    size = sum(exits.values())
    paid = sum(cash.values())
    meta = dict(sample=size, settled=paid, censored=size - paid, age=age, median=None)
    if size < MIN_SAMPLE or paid < MIN_SETTLED:
        return meta
    survival = Decimal(1)
    risk = size
    for delay in sorted(exits):
        if risk < 3:
            break
        survival *= Decimal(risk - cash[delay]) / risk
        if survival <= Decimal("0.5"):
            meta["median"] = delay
            break
        risk -= exits[delay]
    return meta


def estimator(ws, day, filters):
    history = samples(ws, day, filters)

    @lru_cache(maxsize=8192)
    def estimate(key, age):
        return conditional(history.get(key, {}), age)

    return estimate

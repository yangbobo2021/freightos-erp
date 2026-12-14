# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Non-posting evidence for the fee check. Historical values never become asking prices."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from unicodedata import normalize

from django.db.models import F, Min, Q
from django.utils import timezone

from .. import pricing
from ..boards.base import route
from ..carriage.models import RETIRED, CarrierPrice
from ..models import Charge, Quote, Shipment, Stage
from ..money import formatted
from .models import BillLine

DAYS, LIMIT, MIN_JOBS, MIN_BILLS = 180, 60, 5, 3
SCOPE = (
    "customer_id",
    "origin",
    "destination",
    "mode",
    "direction",
    "category",
    "equipment",
    "incoterm",
    "direct",
)


def normalized(item):
    return " ".join(normalize("NFKC", item).casefold().split())


def charges(ws, job):
    current = defaultdict(lambda: dict(total=Decimal(0), examples=[]))
    live = (
        Charge.objects.filter(
            workspace=ws, shipment=job, pass_through=False, opening_balance__isnull=True
        )
        .exclude(state="void")
        .only("direction", "item", "amount", "currency", "number")
        .order_by("pk")
    )
    for c in live.iterator():
        group = current[c.direction, normalized(c.item), c.currency]
        group["total"] += c.amount
        if len(group["examples"]) < 3:
            group["examples"].append(dict(name=c.number, to=f"/charges/{c.pk}"))
    return current


def quoted(ws, job, current):
    if not job.quote_id:
        return None, [], set()
    offer = Quote.objects.filter(
        workspace=ws, pk=job.quote_id, customer_id=job.customer_id, state="won"
    ).first()
    if not offer:
        return None, [], set()
    target = defaultdict(lambda: Decimal(0))
    labels = {}
    for line in pricing.entries(offer):
        for side, k in (("AR", "sell"), ("AP", "buy")):
            if not line[k]:
                continue
            key = side, normalized(line["item"]), line["currency"]
            target[key] += line[k]
            labels[key] = line["item"]
    differences = []
    for key, amount in target.items():
        row = current.get(key)
        if row and amount == row["total"]:
            continue
        side, _, code = key
        differences.append(
            dict(
                direction=side,
                item=labels[key],
                currency=code,
                quoted=formatted(amount, code),
                recorded=formatted(row["total"], code) if row else None,
                examples=row["examples"] if row else [],
            )
        )
    return dict(name=offer.number, to=f"/quotes/{offer.pk}"), differences, set(target)


def cohort(ws, job, today):
    # Exclude cutover jobs: paid historical items are intentionally not imported.
    first = today - timedelta(days=DAYS)
    return list(
        Shipment.objects.filter(
            workspace=ws,
            stage=Stage.CLOSED,
            continuation__isnull=True,
            **{key: getattr(job, key) for key in SCOPE},
        )
        .exclude(pk=job.pk)
        .annotate(
            closed=Min(
                "milestones__occurred_on",
                filter=Q(milestones__stage=Stage.CLOSED, milestones__workspace=ws),
            )
        )
        .filter(closed__range=(first, today - timedelta(days=1)))
        .order_by("-closed", "-pk")
        .values_list("pk", flat=True)[:LIMIT]
    )


def compare(ws, job, sides, recorded, when):
    """An independently billed job can vote once per side and item, in any currency."""
    similar = cohort(ws, job, when)
    pool = defaultdict(set)
    votes = defaultdict(set)
    bills = defaultdict(dict)
    names = {}
    if similar:
        lines = (
            BillLine.objects.filter(
                workspace=ws,
                bill__workspace=ws,
                reserved=True,
                bill__state="issued",
                bill__approved_at__isnull=False,
                bill__reviewer__isnull=False,
                bill__issue_on__lte=when,
                edition=F("bill__edition"),
                charge__workspace=ws,
                charge__shipment_id__in=similar,
                charge__pass_through=False,
                charge__state="paid",
                charge__opening_balance__isnull=True,
            )
            .exclude(bill__reviewer=F("bill__preparer"))
            .order_by("-bill__issue_on", "-pk")
            .values_list(
                "charge__shipment_id", "charge__direction", "item", "bill_id", "bill__number"
            )
        )
        for shipment, side, item, pk, number in lines.iterator():
            key = side, normalized(item)
            pool[side].add(shipment)
            votes[key].add(shipment)
            bills[key][pk] = number
            names.setdefault(key, item)
    hints = []
    existing = {(side, name) for side, name, _ in recorded}
    for key, matched in votes.items():
        side = key[0]
        n = len(pool[side])
        if (
            key in existing
            or sides[side].covered
            and not sides[side].count
            or n < MIN_JOBS
            or len(bills[key]) < MIN_BILLS
            or 5 * len(matched) < 4 * n
        ):
            continue
        hints.append(
            dict(
                direction=side,
                item=names[key],
                matches=len(matched),
                sample=n,
                bills=len(bills[key]),
                examples=[
                    dict(name=number, to=f"/bills/{pk}")
                    for pk, number in list(bills[key].items())[:3]
                ],
            )
        )
    hints.sort(
        key=lambda row: (
            -row["matches"] / row["sample"],
            -row["sample"],
            row["direction"],
            row["item"],
        )
    )
    return dict(
        days=DAYS,
        limit=LIMIT,
        closed=len(similar),
        samples={d: len(pool[d]) for d in ("AR", "AP")},
        total=len(hints),
        patterns=hints[:6],
    )


def inspect(ws, job, sides):
    from ..contracts.procurement import alerts

    current = charges(ws, job)
    quote, differences, agreed = quoted(ws, job, current)
    context = compare(ws, job, sides, set(current) | agreed, timezone.localdate())
    orders = (
        CarrierPrice.objects.filter(
            workspace=ws,
            order__workspace=ws,
            order__shipment=job,
            state__in=("review", "approved"),
            charge__isnull=True,
        )
        .exclude(order__state__in=RETIRED)
        .select_related("order")
        .order_by("pk")
    )
    return dict(
        quote=quote,
        differences=differences,
        history=context,
        purchases=list(alerts(ws, job)),
        orders=[
            dict(name=c.order.number, to=route("carrier-orders", c.order_id), state=c.state)
            for c in orders
        ],
    )

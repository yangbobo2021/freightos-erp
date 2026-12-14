# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Observe patterns on attributable, independently posted AR bills, one vote per bill."""

from collections import defaultdict
from datetime import timedelta
from itertools import groupby
from statistics import median

from django.db.models import F, OuterRef, Subquery
from django.utils import timezone

from ...billing.models import BillLine
from ...metrics.query import instant
from ...models import Milestone, Stage
from ..engine import digest

DAYS = 180
CAP = 60
MINIMUM = 5


def key(account):
    return account["customer"], account["site"], account["currency"]


def match(lines, accounts, today):
    """Reject the entire multi-job bill if any original payer or shipment is unclear."""
    first = lines[0]
    account = None
    delivered = {}
    for row in lines:
        if not row.reserved or row.charge__state not in ("invoiced", "paid"):
            return
        if (
            not row.charge__shipment_id
            or row.charge__shipment__stage == Stage.CANCELLED
            or row.charge__pass_through
            or row.charge__service_customer_id
        ):
            return
        snapshot = row.charge__directory.get("party") or {}
        payer = snapshot.get("id") or row.charge__shipment__customer_id
        site = (snapshot.get("site") or {}).get("id")
        identity = (payer, site, row.bill__currency)
        if account and account != identity:
            return
        account = identity
        target = accounts.get(identity)
        if not target or (
            row.bill__party != target["party"]
            or row.bill__address != target["address"]
            or row.charge__currency != target["currency"]
            or row.charge__party != target["party"]
            or snapshot
            and (
                snapshot.get("number") != target["code"]
                or any(snapshot.get(k) != target[k] for k in ("registration", "country"))
            )
        ):
            return
        delivered[row.charge__shipment_id] = row.delivery
    recorded = timezone.localdate(first.bill__approved_at)
    # A consolidated bill's interval starts at the first delivery. Don't mix a
    # partial observation with bills for which every shipment has a signed day.
    delay = None
    if all(day and day <= today for day in delivered.values()):
        delay = max(0, (recorded - min(delivered.values())).days)
    return account, dict(
        id=first.bill_id,
        number=first.bill__number,
        version=first.bill__version,
        jobs=len(delivered),
        posted=str(recorded),
        delay=delay,
    )


def distributions(ws, accounts, today):
    start = today - timedelta(days=DAYS - 1)
    if not accounts:
        return {}
    delivery = Milestone.objects.filter(
        workspace=ws,
        stage=Stage.DELIVERED,
        shipment_id=OuterRef("charge__shipment_id"),
    ).order_by("occurred_on", "pk")
    # Don't filter individual charges here. Doing so would turn a partly
    # ineligible consolidated bill into a spurious single-job observation.
    source = (
        BillLine.objects.filter(
            workspace=ws,
            bill__workspace=ws,
            charge__workspace=ws,
            bill__direction="AR",
            bill__state="issued",
            bill__approved_at__gte=instant(start),
            bill__approved_at__lt=instant(today + timedelta(days=1)),
            bill__reviewer__isnull=False,
            bill__party__in={a["party"] for a in accounts.values()},
            bill__currency__in={k[2] for k in accounts},
            edition=F("bill__edition"),
        )
        .exclude(bill__preparer=F("bill__reviewer"))
        .annotate(delivery=Subquery(delivery.values("occurred_on")[:1]))
        .order_by("-bill__approved_at", "-bill_id", "sequence")
        .values_list(
            "bill_id",
            "bill__number",
            "bill__version",
            "bill__approved_at",
            "bill__party",
            "bill__currency",
            "bill__address",
            "reserved",
            "charge__directory",
            "charge__state",
            "charge__party",
            "charge__currency",
            "charge__pass_through",
            "charge__shipment_id",
            "charge__shipment__customer_id",
            "charge__shipment__stage",
            "charge__service_customer_id",
            "delivery",
            named=True,
        )
        .iterator(chunk_size=500)
    )
    samples = defaultdict(list)
    for _, members in groupby(source, key=lambda r: r.bill_id):
        if found := match(list(members), accounts, today):
            identity, bill = found
            if len(samples[identity]) < CAP:
                samples[identity].append(bill)
    return {identity: describe(samples[identity]) for identity in accounts}


def describe(samples):
    count = len(samples)
    multiple = sum(s["jobs"] > 1 for s in samples)
    delays = [s["delay"] for s in samples if s["delay"] is not None]
    tendency = "insufficient"
    if count >= MINIMUM:
        if 5 * multiple >= 4 * count:
            tendency = "account"
        elif 5 * (count - multiple) >= 4 * count:
            tendency = "job"
        else:
            tendency = "mixed"
    return dict(
        count=count,
        consolidated=multiple,
        tendency=tendency,
        timed=len(delays),
        median_days=median(delays) if len(delays) >= MINIMUM else None,
        examples=samples[:4],
        stamp=digest(samples),
    )

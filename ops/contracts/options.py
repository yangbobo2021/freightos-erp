# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Build one repeatable decision surface from jobs, approved offers and available capacity."""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from django.db.models import Prefetch, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..air import timetable
from ..application.reliability import reliability
from ..boards.freight import amount_text as fmt
from ..boards.freight import ensure
from ..commitments import due, shipment_dates
from ..models import Quote, Shipment, Stage
from ..money import formatted, unit_text
from ..movement import LANE_FIELDS
from ..pricing import candidate_values, entries
from . import space
from .calendar import Route, route_query
from .fixed import check, constraints
from .models import Allotment, TariffRevision

MAX_JOBS = 24
MAX_POOLS = 96
MAX_OPTIONS = 768
ROUTE = (*LANE_FIELDS, "equipment")
STRATEGIES = {
    "cost": "采购成本|Purchase cost",
    "speed": "交付速度|Delivery time",
    "reliability": "到达可靠性|Arrival reliability",
}


def pending(workspace):
    return (
        Shipment.objects.filter(
            workspace=workspace, stage__in=(Stage.DRAFT, Stage.BOOKED), customer__active=True
        )
        .exclude(allotments__state__in=["held", "used"])
        .filter(Q(quote=None) | Q(quote__contract_snapshot={}))
        .select_related("customer", "consol", "quote")
        .prefetch_related(shipment_dates(workspace))
    )


def stamp(day):
    return day.isoformat() if day else None


def describe(job):
    return dict(
        id=job.pk,
        number=job.number,
        version=job.version,
        stage=job.stage,
        customer=job.customer_id,
        customer_name=job.customer.name,
        customer_version=job.customer.version,
        reference=job.reference,
        goods=job.goods,
        booking=job.booking,
        hbl=job.hbl,
        **{key: getattr(job, key) for key in (*ROUTE, "category", "quantity", "packages")},
        weight=fmt(job.weight),
        volume=fmt(job.volume),
        ready_on=stamp(job.ready_on),
        quote=dict(
            id=job.quote_id,
            version=job.quote.version,
            carrier=job.quote.carrier,
            number=job.quote.number,
            estimated_on=job.quote.timing.get("estimated") or stamp(job.quote.estimated_on),
            requested=job.quote.timing.get("requested"),
        )
        if job.quote_id
        else None,
        consol=dict(
            id=job.consol_id,
            version=job.consol.version,
            number=job.consol.number,
            carrier=job.consol.carrier,
            etd=stamp(job.consol.etd),
            eta=stamp(job.consol.eta),
            cutoff=stamp(job.consol.cutoff),
        )
        if job.consol_id
        else None,
    )


def path(job):
    return tuple(getattr(job, k) for k in ROUTE)


def matching(workspace, jobs):
    lanes = Q()
    for lane in sorted(set(map(path, jobs))):
        lanes |= Q(**dict(zip(ROUTE, lane, strict=True)))
    prices = TariffRevision.objects.filter(
        workspace=workspace, state="active", rate__workspace=workspace
    ).select_related("rate")
    pools = (
        route_query(Allotment.objects.filter(lanes, workspace=workspace, state="active"))
        .filter(quotas__state="active", quotas__category__in={j.category for j in jobs})
        .distinct()
        .order_by("pk")
        .prefetch_related(
            "quotas__customer", Prefetch("quotas__tariffs", queryset=prices, to_attr="prices")
        )
    )
    grouped = defaultdict(list)
    for i, pool in enumerate(pools[: MAX_POOLS + 1]):
        ensure(i < MAX_POOLS, "候选合同过多，请按线路或客户拆分批次。")
        route = Route(pool)
        ledger = space.Balance(pool)
        for q in sorted(pool.quotas.all(), key=lambda q: q.pk):
            if q.state == "active" and q.workspace_id == workspace.pk:
                grouped[path(pool)].append((q, route, ledger))
    return grouped


def service(job, row):
    if not job.consol_id:
        return None
    record = timetable.facts(job)
    if not record:
        return job.consol
    # A whole-job contract suggestion cannot imply that part shipments
    # on distinct, unconfirmed or disrupted flights share one firm schedule.
    firm = record["phase"] == "confirmed" and len(record["batches"]) == 1
    row["consol"]["air_file"] = record["number"]
    row["consol"]["confirmed"] = firm
    if not firm:
        return None
    hops = record["batches"][0]["flights"]
    first, last = hops[0], hops[-1]
    row["consol"].update(
        etd=first["depart"][:10],
        eta=last["arrive"][:10],
        cutoff=stamp(record["cutoff"]),
        flights=[
            dict(id=h["id"], code=h["code"], depart=h["depart"], arrive=h["arrive"]) for h in hops
        ],
    )
    return SimpleNamespace(
        etd=date.fromisoformat(first["depart"][:10]),
        eta=date.fromisoformat(last["arrive"][:10]),
        cutoff=record["cutoff"],
        carrier=job.consol.carrier,
    )


def prices(quote):
    lines = []
    for i, entry in enumerate(entries(quote)):
        line = dict(
            item=entry["item"],
            party=entry["party"],
            buy=str(entry["buy"]),
            units=fmt(entry["units"]),
            unit=unit_text(quote.buy if not i else quote.surcharges[i - 1]["buy"]),
            minimum=unit_text(quote.minimum_buy) if not i and quote.minimum_buy else "",
        )
        if entry["rated"]:
            line["rated"] = entry["rated"]["buy"]
        lines.append(line)
    return lines, formatted(sum(Decimal(line["buy"]) for line in lines), quote.currency)


def option(job, row, candidate, currency, fixed):
    q, route, ledger = candidate
    pool = q.pool
    reasons = []
    out = dict(
        id=q.pk,
        number=q.number,
        pool=pool.pk,
        reference=pool.reference,
        carrier=pool.carrier,
        protected=q.customer_id is not None,
        reasons=reasons,
        remaining=fmt(ledger.available(q)),
        measure=pool.measure,
        quota_version=q.version,
        pool_version=pool.version,
        terms=q.terms,
    )
    if not q.prices:
        reasons.append("unrated")
        return out
    tariff = q.prices[0]
    rate = tariff.rate
    out.update(
        tariff=tariff.pk,
        revision=tariff.seq,
        rate=rate.pk,
        rate_number=rate.number,
        rate_version=rate.version,
        valid_from=stamp(rate.valid_from),
        valid_until=stamp(rate.valid_until),
        currency=rate.currency,
        basis=rate.basis,
        increment=fmt(rate.increment),
        divisor=rate.divisor,
    )
    if not (rate.active and rate.valid_from <= timezone.localdate() <= rate.valid_until):
        reasons.append("expired")
    if currency != rate.currency:
        reasons.append("currency")
    if job.consol_id:
        if not fixed:
            reasons.append("split")
        elif fixed.carrier.strip().casefold() != pool.carrier.strip().casefold():
            reasons.append("carrier")
        elif not pool.start <= job.consol.etd <= pool.end:
            reasons.append("service")
    if (
        job.quote_id
        and job.quote.carrier
        and job.quote.carrier.strip().casefold() != pool.carrier.strip().casefold()
    ):
        reasons.append("quoted")
    fixed = check(row, route, fixed, reasons)
    if reasons:
        return out
    quote = Quote(**candidate_values(rate, row, {"id": job.customer_id}))
    deadline = date.fromisoformat(row["deadline"]) if row["deadline"] else None
    try:
        out["lines"], out["buy"] = prices(quote)
        earliest = None
        if order := row["linehaul"]:
            earliest = max(
                route.today(), quote.ready_on or date.min, date.fromisoformat(order["start"])
            )
        info = space.commercial(
            rate,
            quote,
            check=False,
            route=route,
            ledger=ledger,
            deadline=deadline,
            fixed=fixed,
            ready=earliest,
        )
    except ValidationError as exc:
        missing = [k for k in ("volume", "weight") if k in exc.detail]
        reasons.extend(missing or ["inputs" if "buy" not in out else "calendar"])
        return out
    out["projection"] = info
    if not info["within"] or info["departure"] < out["valid_from"]:
        reasons.append("period")
    if fixed:
        if info["departure"] != stamp(fixed.etd):
            reasons.append("service")
        if hasattr(fixed, "slots") and any(
            step["depart"] != stamp(slot[0])
            for step, slot in zip(info["schedule"], fixed.slots, strict=True)
        ):
            reasons.append("legs")
        if fixed.cutoff and info["ready"] > stamp(fixed.cutoff):
            reasons.append("cutoff")
    if order and info["departure"] > order["end"]:
        reasons.append("delegated")
    if not info["on_time"]:
        reasons.append("deadline")
    if not info["capacity_ok"]:
        reasons.append("space")
    return out


def evaluate(workspace, criteria, jobs):
    groups = matching(workspace, list(jobs.values()))
    ledgers = {}
    quotas = {}
    evidence = {}
    rows = []
    count = 0
    for line in criteria["jobs"]:
        job = jobs[line["shipment"]]
        row = describe(job)
        row.update(line)
        constraints(job, row)
        row["options"] = []
        row["deadline"] = min(
            (
                d
                for d in (
                    line["deadline"],
                    (row["linehaul"] or {}).get("deadline"),
                    (row["quote"] or {}).get("estimated_on"),
                    stamp(due(job)),
                )
                if d
            ),
            default=None,
        )
        fixed = service(job, row)
        options = row["options"]
        for candidate in groups[path(job)]:
            q, _, balance = candidate
            if q.category != job.category or q.customer_id not in (None, job.customer_id):
                continue
            count += 1
            ensure(count <= MAX_OPTIONS, "候选合同过多，请按线路或客户拆分批次。")
            quotas[q.pk] = q
            ledgers[q.pool_id] = balance
            options.append(option(job, row, candidate, criteria["currency"], fixed))
        if names := tuple(sorted({o["carrier"] for o in options if not o["reasons"]})):
            key = (path(job), job.consol_id, names)
            if key not in evidence:
                evidence[key] = reliability(workspace, row, names, current=job.consol)
            for o in options:
                if not o["reasons"]:
                    o["history"] = evidence[key][o["carrier"]]
        rows.append(row)
    return rows, quotas, ledgers

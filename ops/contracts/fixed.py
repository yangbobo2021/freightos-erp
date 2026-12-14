# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Promises already attached to this shipment take precedence over an earlier theoretical slot."""

from datetime import date, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from django.utils import timezone

from ..carriage.models import RETIRED
from ..sea.service import changed


def local_date(value, calendar):
    return timezone.localdate(value, timezone=ZoneInfo(calendar.zone))


def constraints(job, row):
    row["legs"] = [
        dict(
            id=leg.pk,
            version=leg.version,
            sequence=leg.sequence,
            origin=leg.origin,
            destination=leg.destination,
            mode=leg.mode,
            carrier=leg.carrier,
            depart=leg.depart_at.isoformat(),
            arrive=leg.arrive_at.isoformat(),
            departed=bool(leg.departed_at),
        )
        for leg in sorted(job.legs.all(), key=lambda leg: leg.sequence)
        if not leg.void_reason
    ]
    row["linehaul"] = next(
        (
            dict(
                id=o.pk,
                number=o.number,
                state=o.state,
                version=o.version,
                carrier=o.carrier,
                start=str(timezone.localdate(o.ready_at)),
                end=str(timezone.localdate(o.collect_by)),
                deadline=str(timezone.localdate(o.due_at)),
                moving=bool(o.collected_at),
            )
            for o in job.carrier_orders.all()
            if o.purpose == "main" and o.state not in RETIRED
        ),
        None,
    )
    row["ocean"] = None
    for p in job.sea_parts.all():
        if p.active:
            b = p.booking
            row["ocean"] = dict(
                id=b.pk,
                number=b.number,
                version=b.version,
                state=b.state,
                review=b.consol_id != job.consol_id
                or b.state not in ("draft", "requested", "confirmed")
                or changed(b),
            )
            break


def check(row, route, service, reasons):
    if row["ocean"] and row["ocean"]["review"]:
        reasons.append("ocean")
    if order := row["linehaul"]:
        if (
            order["moving"]
            or order["carrier"].casefold().strip() != route.pool.carrier.casefold().strip()
        ):
            reasons.append("delegated")
    if not row["legs"]:
        return service
    legs = row["legs"]
    if len(legs) != len(route.legs):
        reasons.append("legs")
        return service
    slots = []
    for i, (s, (contract, _)) in enumerate(zip(legs, route.legs, strict=True)):
        if (
            s["departed"]
            or s["sequence"] != contract.seq
            or any(s[k] != getattr(contract, k) for k in ("origin", "destination", "mode"))
            or (
                len(legs) == 1
                and s["carrier"].strip().casefold() != route.pool.carrier.strip().casefold()
            )
        ):
            reasons.append("legs")
            return service
        arrival_calendar = (
            route.legs[i + 1][0].calendar if i + 1 < len(legs) else route.pool.delivery
        )
        slots.append(
            (
                local_date(datetime.fromisoformat(s["depart"]), contract.calendar),
                local_date(datetime.fromisoformat(s["arrive"]), arrival_calendar),
            )
        )
    if service and slots[0][0] != service.etd:
        reasons.append("legs")
    return SimpleNamespace(
        etd=slots[0][0],
        eta=max(slots[-1][1], service.eta if service else date.min),
        cutoff=service.cutoff if service else None,
        slots=slots,
    )

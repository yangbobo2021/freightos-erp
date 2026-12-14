# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A house is a physical share of a master. Follow its loads, not all cargo on the flight."""

from collections import defaultdict

from django.db.models import Prefetch
from django.http import Http404
from django.utils import timezone

from ..models import Stage
from . import shortages
from .common import ACTIVE, Amount, local_time
from .models import AirIncident, GroundReceipt, Hop, Packing
from .timetable import live_for


def matching(rows, load):
    # Different international offices may use the same waybill label. The local load
    # and leg are authoritative. A missing tally isn't proof that zero pieces arrived.
    return next((r for r in rows if str(r.get("load")) == str(load.pk)), None)


def packing(p):
    unit = p.unit
    return {
        **Amount.of(p).payload(),
        "receipt": p.receipt,
        "unit": dict(
            id=unit.pk,
            code=unit.code,
            seal=unit.seal,
            state=unit.state,
            returned=unit.return_receipt,
        )
        if unit
        else None,
    }


def issue(i):
    task = i.task
    return dict(
        id=i.pk,
        number=i.number,
        kind=i.kind,
        state=i.state,
        pending=shortages.pending(i),
        pieces=i.pieces,
        recovered=i.recovered,
        outstanding=shortages.outstanding(i),
        lost=shortages.lost(i),
        report=i.report,
        occurred=i.occurred,
        resolution=i.resolution,
        history=[
            dict(
                at=row["at"],
                actor=row["actor"],
                pieces=row["pieces"],
                action=row.get("action", "recover" if i.kind == "short" else "resolve"),
                evidence=row["evidence"],
                reply=row.get("reply", ""),
            )
            for row in i.history
        ],
        recovery=dict(id=i.recovery_id, number=i.recovery.number) if i.recovery_id else None,
        task=dict(
            id=task.pk,
            number=task.number,
            owner=task.owner.user.get_username() if task.owner_id else "",
            due=task.due_on,
            completed=task.completed_at,
        ),
        flight=i.hop.flight.code,
        hop=i.hop_id,
        booking=i.hop.booking_id,
    )


def sector(h, load, destination):
    f = h.flight
    station = None
    for receipt in h.active_receipts:
        if match := matching(receipt.tallies, load):
            station = dict(
                agent=receipt.agent,
                reference=receipt.reference,
                **Amount.from_payload(match).payload(),
            )
    row = matching(h.tallies, load)
    return dict(
        hop=h.pk,
        sequence=h.sequence,
        flight=f.pk,
        code=f.code,
        carrier=f.carrier,
        origin=f.origin,
        destination=f.destination,
        scheduled=[local_time(f.depart, f.origin), local_time(f.arrive, f.destination)],
        final=destination,
        partner=h.partner,
        status=f.state,
        state=h.state,
        accepted=h.accepted,
        acceptance=h.acceptance,
        station=station,
        packing=[packing(p) for p in h.house_packing if p.load_id == load.pk],
        depart=h.depart,
        lift=h.lift,
        arrive=h.arrive,
        receipt=h.receipt,
        tally={k: row[k] for k in ("expected", "pieces", "condition", "affected")} if row else None,
        resolution=h.resolution,
    )


def trace(job):
    if job.mode != "air" or not job.consol_id:
        raise Http404
    ws = job.workspace_id
    house = (
        live_for(job)
        .filter(workspace_id=ws, file__workspace_id=ws)
        .select_related("file__waybill")
        .first()
    )
    if not house:
        raise Http404
    file = house.file
    parts = (
        Packing.objects.filter(workspace_id=ws, load__house=house, active=True)
        .select_related("unit")
        .order_by("id")
    )
    stations = GroundReceipt.objects.filter(workspace_id=ws, withdrawn__isnull=True)
    hops = (
        Hop.objects.filter(workspace_id=ws, active=True)
        .select_related("flight")
        .order_by("sequence")
        .prefetch_related(
            Prefetch("packing", queryset=parts, to_attr="house_packing"),
            Prefetch("ground_receipts", queryset=stations, to_attr="active_receipts"),
        )
    )
    loads = (
        house.loads.filter(
            workspace_id=ws, booking__file=file, booking__state__in=ACTIVE, pieces__gt=0
        )
        .select_related("booking")
        .prefetch_related(Prefetch("booking__hops", queryset=hops, to_attr="effective_legs"))
        .order_by("id")
    )
    issues = list(
        AirIncident.objects.filter(workspace_id=ws, house=house)
        .select_related("task__owner__user", "hop__flight", "recovery")
        .order_by("occurred", "id")
    )
    by_leg = defaultdict(list)
    for incident in issues:
        by_leg[incident.hop_id].append(incident)

    batches = []
    assigned = tallied = received = late = lost = missing = 0
    for load in loads:
        b = load.booking
        legs = b.effective_legs
        assigned += load.pieces
        sectors = []
        for hop in legs:
            end = hop is legs[-1] and hop.flight.destination == job.destination
            step = sector(hop, load, end)
            sectors.append(step)
            if end and step["tally"] is not None:
                tallied += load.pieces
                received += step["tally"]["pieces"]
                for i in by_leg[hop.pk]:
                    # Offloads are rebooked on a new load. Damage and overage
                    # resolutions never create additional pieces at destination.
                    if i.kind == "short":
                        late += i.recovered
                        lost += shortages.lost(i)
                        missing += shortages.outstanding(i)
        batches.append(
            dict(
                id=b.pk,
                number=b.number,
                load=load.pk,
                state=b.state,
                review=b.review,
                confirmation=b.confirmation,
                **Amount.of(load).payload(),
                sectors=sectors,
            )
        )
    return dict(
        checked_at=timezone.now(),
        zone=timezone.get_current_timezone_name(),
        shipment=job.pk,
        number=job.number,
        direction=job.direction,
        stage=job.stage,
        file=file.pk,
        reference=file.number,
        mawb=file.waybill.code,
        house=house.pk,
        label=house.label,
        direct=job.direct,
        **Amount.of(house).payload(),
        review=house.review,
        reviewed=house.reviewed_at,
        breakdown=file.received,
        evidence=file.evidence,
        released=house.released_at,
        recipient=house.release_to,
        receipt=house.receipt,
        undelivered=job.stage == Stage.UNDELIVERED,
        batches=batches,
        issues=[issue(i) for i in issues],
        totals=dict(
            assigned=assigned,
            untallied=house.pieces - tallied,
            received=received if tallied else None,
            recovered=late,
            lost=lost,
            missing=missing,
            recorded=received + late if tallied else None,
            open=sum(i.state == "open" for i in issues),
        ),
    )

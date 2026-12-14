# SPDX-FileCopyrightText: 2026 yangbobo2021
"""House-level dates. A master can include jobs on different flights."""

from django.db.models import Case, DateField, Exists, F, OuterRef, Q, Subquery, Sum, When
from django.db.models.functions import TruncDate
from django.utils import timezone

from .common import ACTIVE, CONFIRMED, Amount, local_time
from .models import AirLoad, Hop, House


def live(prefix=""):
    return House.objects.filter(
        shipment_id=OuterRef(prefix + "pk"), file__consol_id=OuterRef(prefix + "consol_id")
    ).exclude(file__state="cancelled")


def plan_day(field, prefix=""):
    """Query expression for filtering, grouping and comparing effective job dates.

    Loads can only be split with positive pieces, weight and volume, and split()
    requires the final share to exhaust all three. Sum pieces once per load,
    outside the hop join so that connecting flights never increase the numerator.
    """
    assert field in ("etd", "eta", "cutoff")
    amounts = (
        AirLoad.objects.filter(
            house__shipment_id=OuterRef(prefix + "pk"),
            booking__state__in=CONFIRMED,
            booking__review=False,
            pieces__gt=0,
        )
        .exclude(house__file__state="cancelled")
        .values("house_id")
        .annotate(n=Sum("pieces"))
        .values("n")
    )
    hops = Hop.objects.filter(
        booking__loads__house__shipment_id=OuterRef(prefix + "pk"),
        booking__loads__pieces__gt=0,
        active=True,
        booking__state__in=CONFIRMED,
        booking__review=False,
    ).exclude(booking__file__state="cancelled")
    if field == "eta":
        hops = hops.filter(flight__destination=OuterRef(prefix + "destination"))
    else:
        hops = hops.filter(sequence=1)
    clock = "flight__" + {"eta": "arrive", "etd": "depart", "cutoff": "cutoff"}[field]
    times = hops.order_by(clock if field == "cutoff" else "-" + clock).values(clock)
    return Case(
        When(
            ~Q(**{prefix + "mode": "air"}) | ~Exists(live(prefix)),
            then=F(prefix + "consol__" + field),
        ),
        When(**{prefix + "packages": Subquery(amounts[:1])}, then=TruncDate(Subquery(times[:1]))),
        default=None,
        output_field=DateField(),
    )


def facts(job):
    if job.mode != "air" or not job.consol_id:
        return None
    if not hasattr(job, "_air_plan"):
        job._air_plan = timetable(job)
    return job._air_plan


def checkpoint_due(hop):
    """The agent controls its own acceptance cut-off. Use the published takeoff there."""
    f = hop.flight
    if hop.state == "planned":
        return f.depart if hop.partner else f.cutoff or f.depart
    if hop.state == "accepted":
        return f.depart
    if hop.state == "departed":
        return f.arrive
    return None


PROOF = {
    "planned": ("accept", "核对航段收运凭据", "Check freight acceptance"),
    "accepted": ("depart", "核对实际起飞凭据", "Check proof of uplift"),
    "departed": ("arrive", "核对航段到达凭据", "Check arrival evidence"),
}


def overdue_proof(sectors, now):
    """Only the next handover is actionable. Tallies and incidents have their own workflow."""
    hop = next((h for h in sectors if h.state != "completed"), None)
    if not hop or hop.flight.state != "scheduled":
        return None
    due = checkpoint_due(hop)
    if due is None or now < due:
        return None
    flight = hop.flight
    kind, zh, en = PROOF[hop.state]
    airport = flight.destination if kind == "arrive" else flight.origin
    return dict(
        kind=kind,
        title=[zh, en],
        hop=hop.pk,
        revision=hop.version,
        flight=flight.pk,
        sequence=hop.sequence,
        code=flight.code,
        airport=airport,
        at=local_time(due, airport),
    )


def missing_proof(air):
    return any(part.get("proof") for part in air["batches"])


def timetable(job):
    house = live_for(job).select_related("file").first()
    if not house:
        return None
    rows = (
        house.loads.filter(pieces__gt=0, booking__state__in=ACTIVE)
        .order_by("id")
        .select_related("booking")
        .prefetch_related("booking__hops__flight")
    )
    now = timezone.now()
    parts = []
    assigned = Amount()
    held = Amount()
    flights = []
    for row in rows:
        b = row.booking
        assigned += Amount.of(row)
        sectors = sorted([h for h in b.hops.all() if h.active], key=lambda h: h.sequence)
        proof = None
        if b.state in CONFIRMED and not b.review and sectors:
            proof = overdue_proof(sectors, now)
            held += Amount.of(row)
            flights.append(sectors)
        parts.append(
            dict(
                id=b.pk,
                number=b.number,
                state=b.state,
                review=b.review,
                proof=proof,
                request=b.request_ref,
                pieces=row.pieces,
                flights=[
                    dict(
                        id=h.flight_id,
                        partner=h.partner,
                        code=h.flight.code,
                        origin=h.flight.origin,
                        destination=h.flight.destination,
                        status=h.flight.state,
                        handling=h.state,
                        depart=local_time(h.flight.depart, h.flight.origin),
                        arrive=local_time(h.flight.arrive, h.flight.destination),
                        departed=h.depart,
                        arrived=h.arrive,
                    )
                    for h in sectors
                ],
            )
        )
    ready = held == Amount.of(house)

    def day(values, rule=max):
        return timezone.localdate(rule(values)) if ready else None

    return dict(
        file=house.file_id,
        file_state=house.file.state,
        number=house.file.number,
        label=house.label,
        house=house.pk,
        pieces=house.pieces,
        unassigned=house.pieces - assigned.pieces,
        confirmed=held.pieces,
        phase="confirmed" if ready else "review" if any(p["review"] for p in parts) else "pending",
        etd=day(f[0].flight.depart for f in flights),
        eta=day(f[-1].flight.arrive for f in flights),
        cutoff=day((f[0].flight.cutoff for f in flights), min)
        if all(f[0].flight.cutoff and not f[0].partner for f in flights)
        else None,
        zone=timezone.get_current_timezone_name(),
        batches=parts,
        reviewed=bool(house.reviewed_at),
        released=house.released_at,
    )


def live_for(job):
    return job.airhouses.filter(file__consol_id=job.consol_id).exclude(file__state="cancelled")

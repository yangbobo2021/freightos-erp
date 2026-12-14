# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Collect only open reviews about this service, including an actual misconnection."""

from collections import defaultdict

from django.db.models import Prefetch

from ..commitments import due, shipment_dates
from ..models import Stage, Task
from ..notices.timing import station_time
from . import planner
from .common import Amount
from .models import AirBooking, AirLoad, Hop


def service(f):
    return dict(
        id=f.pk,
        version=f.version,
        number=f.number,
        code=f.code,
        carrier=f.carrier,
        origin=f.origin,
        destination=f.destination,
        state=f.state,
        depart=station_time(f.depart, f.origin),
        arrive=station_time(f.arrive, f.destination),
        cutoff=station_time(f.cutoff, f.origin),
    )


def tasks_by_order(flight, orders):
    by_booking = defaultdict(list)
    active = {b.pk for b in orders}
    if active:
        tasks = (
            Task.objects.filter(
                workspace_id=flight.workspace_id,
                completed_at=None,
                managed=True,
                source__startswith="flight-",
                shipment_id__in={part.house.shipment_id for b in orders for part in b.loads.all()},
            )
            .order_by("id")
            .values("id", "number", "version", "source", "shipment_id", "owner_id")
        )
        for row in tasks:
            bits = row.pop("source").split("-")
            if len(bits) != 4 or not bits[1].isdecimal() or not bits[2].isdecimal():
                continue
            order = int(bits[1])
            if order in active:
                by_booking[order].append(dict(row, flight=int(bits[2]), actual=bits[3] == "actual"))
    return by_booking


def waiting(flight, ids=None):
    ws = flight.workspace_id
    sectors = (
        Hop.objects.filter(workspace_id=ws, active=True)
        .select_related("flight")
        .prefetch_related("packing", "ground_receipts", "incidents")
    )
    loads = (
        AirLoad.objects.filter(workspace_id=ws)
        .select_related("house__shipment__quote")
        .prefetch_related(shipment_dates(flight.workspace, "house__shipment__"))
        .order_by("pk")
    )
    query = (
        AirBooking.objects.filter(
            workspace_id=ws,
            file__workspace_id=ws,
            review=True,
            state__in=("requested", "confirmed", "travelling"),
            pk__in=Hop.objects.filter(
                workspace_id=ws,
                flight=flight,
                active=True,
                depart=None,
            ).values("booking_id"),
        )
        .select_related("file__waybill", "file__consol")
        .prefetch_related(Prefetch("hops", queryset=sectors), Prefetch("loads", queryset=loads))
        .order_by("id")
    )
    if ids is not None:
        query = query.filter(pk__in=ids)
    items = list(query)
    tasks = tasks_by_order(flight, items)
    return {
        r.pk: (r, tasks[r.pk]) for r in items if any(t["flight"] == flight.pk for t in tasks[r.pk])
    }


def barrier(order, tasks):
    active = planner.active_hops(order)
    remaining = [h for h in active if not h.depart]
    if any(h.partner for h in remaining):
        return "partner"
    if any(
        h.accepted
        or any(p.active for p in h.packing.all())
        or any(not t.withdrawn for t in h.ground_receipts.all())
        for h in remaining
    ):
        return "physical"
    if any(i.state == "open" for h in active for i in h.incidents.all()):
        return "incident"
    if len({t["flight"] for t in tasks}) > 1:
        return "multiple"
    if not remaining or not order.loads.all() or order.file.state != "open":
        return "closed"
    for part in order.loads.all():
        job = part.house.shipment
        if (
            job.workspace_id != order.workspace_id
            or job.consol_id != order.file.consol_id
            or part.house.file_id != order.file_id
            or job.stage in (*Stage.terminal(), Stage.ARRIVED, Stage.DELIVERED, Stage.RELEASED)
            or part.house.released_at
        ):
            return "closed"
    return ""


def detail(order, tasks):
    start, after, flown = planner.start_of(order)
    destination = order.file.consol.destination
    legs = []
    for h in planner.active_hops(order):
        f = h.flight
        legs.append(
            dict(
                service(f),
                hop=h.pk,
                hop_version=h.version,
                progress=h.state,
                partner=h.partner,
                actual_depart=station_time(h.depart, f.origin),
                actual_arrive=station_time(h.arrive, f.destination),
            )
        )
    loads = []
    for load in order.loads.all():
        house = load.house
        job = house.shipment
        loads.append(
            dict(
                id=load.pk,
                version=load.version,
                house=house.label,
                house_version=house.version,
                shipment=job.pk,
                number=job.number,
                job_version=job.version,
                stage=job.stage,
                customer=job.customer_name,
                ready=job.ready_on,
                deadline=due(job),
                **Amount.of(load).payload(),
            )
        )
    return dict(
        id=order.pk,
        number=order.number,
        version=order.version,
        state=order.state,
        file=order.file_id,
        file_version=order.file.version,
        master=order.file.waybill.code,
        master_version=order.file.waybill.version,
        consol=order.file.consol_id,
        consol_version=order.file.consol.version,
        origin=start,
        destination=destination,
        min_transfer=order.min_transfer,
        after=station_time(after, start),
        flown=len(flown),
        legs=legs,
        loads=loads,
        deadline=min((j["deadline"] for j in loads if j["deadline"]), default=None),
        ready=max((j["ready"] for j in loads if j["ready"]), default=None) if not flown else None,
        tasks=tasks,
        blocked=barrier(order, tasks),
        **Amount.of(order).payload(),
    )

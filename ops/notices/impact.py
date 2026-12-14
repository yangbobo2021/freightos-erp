# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Use the existing booking and vessel controls for both previews and application."""

from collections import defaultdict
from datetime import datetime, timedelta

from django.db.models import Prefetch
from django.utils import timezone

from .. import schedule
from ..access import Conflict
from ..air import flights
from ..air.common import GROUND, Amount
from ..air.models import AirLoad, Flight, Hop
from ..air.planner import active_hops, start_of
from ..commitments import due, shipment_dates
from ..dispatches.models import DispatchNotice
from ..models import Consol
from ..records import ensure_open
from .matching import AIR
from .timing import station_time


def target(ws, mode, pk):
    if mode == "ocean":
        return Consol.objects.filter(workspace=ws, pk=pk).first()
    loads = (
        AirLoad.objects.select_related("house__shipment__owner__user", "house__shipment__quote")
        .prefetch_related(shipment_dates(ws, "house__shipment__"))
        .order_by("id")
    )
    segments = Hop.objects.select_related("flight").prefetch_related("flight__hops__booking")
    bookings = (
        Hop.objects.filter(active=True, workspace=ws)
        .select_related("booking__file__consol", "booking__file__waybill")
        .prefetch_related(
            Prefetch("booking__loads", queryset=loads), Prefetch("booking__hops", queryset=segments)
        )
        .order_by("booking_id", "id")
    )
    return (
        Flight.objects.filter(workspace=ws, pk=pk)
        .prefetch_related(Prefetch("hops", queryset=bookings))
        .first()
    )


def dispatches(ws, rows):
    by_id = defaultdict(list)
    notices = (
        DispatchNotice.objects.filter(workspace=ws, shipment_id__in={r["id"] for r in rows})
        .exclude(state="void")
        .order_by("pk")
    )
    for n in notices:
        by_id[n.shipment_id].append(
            dict(
                id=n.pk,
                number=n.number,
                version=n.version,
                state=n.state,
                topic=n.topic,
                audience=n.audience,
            )
        )
    for row in rows:
        row["notices"] = by_id[row["id"]]


def sector(hop, affected, proposed):
    f = hop.flight
    dates = proposed if f.pk == affected.pk else {key: getattr(f, key) for key in AIR}
    return dict(
        id=f.pk,
        code=f.code,
        version=f.version,
        hop=hop.pk,
        hop_version=hop.version,
        state=hop.state,
        origin=f.origin,
        destination=f.destination,
        partner=hop.partner,
        changed=f.pk == affected.pk,
        cutoff=station_time(dates["cutoff"], f.origin),
        depart=station_time(hop.depart or dates["depart"], f.origin),
        arrive=station_time(hop.arrive or dates["arrive"], f.destination),
        departed=bool(hop.depart),
        arrived=bool(hop.arrive),
    )


def connection(order, affected, proposed, cancel):
    sequence = active_hops(order)
    sectors = [sector(s, affected, proposed) for s in sequence]
    _, available, flown = start_of(order)
    risks = []
    for i in range(len(flown), len(sequence)):
        hop = sequence[i]
        f = hop.flight
        current = f.pk == affected.pk
        depart = proposed["depart"] if current else f.depart
        cutoff = proposed["cutoff"] if current else f.cutoff
        if available is not None and not cancel:
            late = bool(not hop.partner and cutoff and cutoff < available)
            gap = (depart - available) // timedelta(minutes=1)
            risks.append(
                dict(
                    station=f.origin,
                    incoming=sequence[i - 1].flight.code,
                    outgoing=f.code,
                    available=station_time(available, f.origin),
                    minutes=gap,
                    required=order.min_transfer,
                    cutoff_missed=late,
                    too_short=gap < order.min_transfer,
                )
            )
        available = proposed["arrive"] if current else f.arrive
    return sectors, risks


def airborne(req, flight, selection, operation, proof):
    if not flights.planned(flight):
        raise Conflict("该航班已停用，请重新核对。")
    change = {k: selection.get(k) for k in AIR}
    change.update(operation=operation, evidence=proof)
    proposed, cancel, affected, key = flights.check_change(flight, change)
    if (
        Flight.objects.filter(
            workspace=req.workspace,
            code=flight.code,
            origin=flight.origin,
            depart=proposed["depart"],
        )
        .exclude(pk=flight.pk)
        .exists()
    ):
        raise Conflict("新起飞时刻已有相同航班，请先核实是否需要改配。")
    bookings = []
    jobs = []
    for order, rebook in affected:
        segments, links = connection(order, flight, proposed, cancel)
        final = (
            None if rebook else timezone.localdate(datetime.fromisoformat(segments[-1]["arrive"]))
        )
        first = segments[0]
        cutoff = (
            None
            if cancel or first["departed"]
            else timezone.localdate(datetime.fromisoformat(first["cutoff"] or first["depart"]))
        )
        bookings.append(
            dict(
                id=order.pk,
                version=order.version,
                number=order.number,
                state=order.state,
                file=order.file_id,
                file_version=order.file.version,
                master=order.file.waybill.code,
                review=order.review,
                legs=segments,
                connections=links,
                rebook=rebook,
                **Amount.of(order).payload(),
            )
        )
        for load in order.loads.all():
            house = load.house
            j = house.shipment
            ensure_open(j)
            if (
                j.workspace_id != req.workspace.pk
                or house.file_id != order.file_id
                or j.consol_id != order.file.consol_id
            ):
                raise Conflict("分单与订舱资料不一致，请重新核对。")
            owner = (
                j.owner if j.owner_id and j.owner.active and j.owner.role in GROUND else req.member
            )
            by = due(j)
            jobs.append(
                dict(
                    id=j.pk,
                    number=j.number,
                    version=j.version,
                    stage=j.stage,
                    customer=j.customer_name,
                    house=house.label,
                    owner=owner.pk,
                    assignee=owner.user.first_name or owner.user.username,
                    owner_version=owner.version,
                    load=load.pk,
                    load_version=load.version,
                    house_version=house.version,
                    booking=order.pk,
                    master=order.file.waybill.code,
                    **Amount.of(load).payload(),
                    rebook=rebook,
                    delivery_by=by,
                    last_arrival=final,
                    office_zone=req.workspace.time_zone,
                    cutoff_day=cutoff,
                    ready_on=j.ready_on,
                    deadline=by if by and final and by < final else None,
                    ready=j.ready_on if cutoff and j.ready_on and j.ready_on > cutoff else None,
                )
            )
    dispatches(req.workspace, jobs)
    return dict(
        jobs=jobs, bookings=bookings, task_count=len(jobs), today=timezone.localdate()
    ), dict(change, snapshot=key)


def sailing(req, consol, selection, operation, proof):
    inputs = schedule.assess(req, consol, proof, selection)
    p = inputs[0]
    jobs = [{k: v for k, v in row.items() if k != "draft"} for row in p["jobs"]]
    dispatches(req.workspace, jobs)
    return dict(
        jobs=jobs,
        affected=p["affected"],
        changes=p["changes"],
        replaces=p["replaces"],
        task_count=len(jobs),
        today=p["today"],
        signature=p["signature"],
    ), inputs


def publish(req, mode, source, inputs):
    if mode == "air":
        return flights.apply_change(req, source, inputs)
    return schedule.apply_change(req, source, inputs)

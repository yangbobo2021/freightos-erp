# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Only the shipment's own facts cross the customer boundary."""

from django.db.models import CharField, Exists, OuterRef, Q, Value
from django.db.models.functions import Cast, Concat
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.response import Response

from ..access import positive_id
from ..air.common import CONFIRMED
from ..air.models import AirIncident
from ..air.timetable import facts as flights
from ..air.timetable import live, plan_day
from ..carriage import outturn
from ..carriage.models import CarrierOrder, DeliveryVariance
from ..milestones import actual_days
from ..models import Container, Stage, Task
from ..movement import CONTAINERS, Direction, Mode, itinerary
from ..sea.jobs import loads
from ..sea.models import SeaClaim, SeaPart, SeaUnit, Stuffing
from ..sea.service import DEVIATION, changed
from .access import ClientEndpoint, jobs
from .pages import page, read


def published(req):
    q = jobs(req)
    if req.portal.scope != "selected":
        q = q.exclude(stage=Stage.DRAFT)
    return q


def boxes(term):
    key = OuterRef("pk")
    single = Container.objects.filter(shipment_id=key, code__icontains=term)
    assigned = SeaUnit.objects.filter(
        part__shipment_id=key, part__active=True, code__icontains=term
    ).exclude(state="void")
    shared = Stuffing.objects.filter(
        part__shipment_id=key, part__active=True, unit__code__icontains=term, voided=""
    ).exclude(unit__state="void")
    return Exists(single) | Exists(assigned) | Exists(shared)


def find(rows, term):
    if not term:
        return rows
    return rows.filter(
        Q(number__icontains=term)
        | Q(hbl__icontains=term)
        | Q(reference__icontains=term)
        | Q(origin__icontains=term)
        | Q(destination__icontains=term)
        | Q(direct=True, consol__mbl__icontains=term)
        | boxes(term)
    )


def with_facts(req, rows):
    # All EXISTS predicates are correlated to a permitted house, including
    # for holds on shared equipment. No JOIN that can multiply rows or totals.
    here = OuterRef("pk")
    short = DeliveryVariance.objects.filter(shipment_id=here, state__in=("open", "review"))
    hold = CarrierOrder.objects.filter(shipment_id=here, state="hold")
    sea = SeaClaim.objects.filter(item__part__shipment_id=here, state="open")
    air = AirIncident.objects.filter(house__shipment_id=here).filter(
        Q(state="open") | Q(state="claim", house__file__state="open")
    )
    check = Task.objects.filter(
        workspace=req.workspace,
        managed=True,
        source=DEVIATION,
        completed_at=None,
        work_link=Concat(Value("/work/ocean-bookings/"), Cast(OuterRef("booking_id"), CharField())),
    )
    parts = SeaPart.objects.filter(shipment_id=here, active=True).filter(
        ~Q(booking__state__in=("confirmed", "moving", "received", "closed")) | Exists(check)
    )
    return (
        rows.select_related("consol")
        .annotate(
            delivery_review=Exists(short),
            trucking_hold=Exists(hold),
            sea_claim=Exists(sea),
            air_issue=Exists(air),
            sea_change=Exists(parts),
            air_plan=Exists(live()),
            etd=plan_day("etd"),
            eta=plan_day("eta"),
        )
        .prefetch_related("milestones", "legs")
    )


FINISHED = (Stage.DELIVERED, *Stage.terminal())
ISSUES = Q(delivery_review=True) | Q(trucking_hold=True) | Q(sea_claim=True) | Q(air_issue=True)
UNCERTAIN = (Q(sea_change=True) | Q(air_plan=True, eta__isnull=True)) & ~Q(stage__in=FINISHED)
VIEWS = {
    "live": ~Q(stage__in=FINISHED),
    "attention": ISSUES | UNCERTAIN,
    "done": Q(stage__in=FINISHED),
}


def planned(j, legs, pending):
    if pending or j.stage in (Stage.CANCELLED, Stage.DRAFT):
        return None, None
    etd, eta = j.etd, j.eta
    if legs and not j.air_plan:
        if legs[0].origin == j.origin:
            etd = timezone.localdate(legs[0].depart_at)
        if legs[-1].destination == j.destination:
            eta = timezone.localdate(legs[-1].arrive_at)
    return etd, eta


def batches(a):
    if not a:
        return None
    fields = ("code", "origin", "destination", "depart", "arrive", "departed", "arrived")
    return dict(
        confirmed=a["confirmed"],
        total=a["pieces"],
        batches=[
            dict(pieces=b["pieces"], flights=[{k: f[k] for k in fields} for f in b["flights"]])
            for b in a["batches"]
            if b["state"] in CONFIRMED and not b["review"]
        ],
    )


def units(j, part):
    rows = (
        [
            {k: u[k] for k in ("code", "equipment", "pieces", "status", "events")}
            for u in loads(part)
        ]
        if part
        else []
    )
    seen = {x["code"] for x in rows}
    for c in j.containers.all().order_by("code"):
        if c.code not in seen:
            rows.append(
                dict(
                    code=c.code,
                    equipment=j.equipment,
                    pieces=None,
                    status=["已还箱", "Returned"] if c.returned else ["已分配", "Assigned"],
                    events=[],
                )
            )
    return rows


def item(j, detail=False):
    legs = sorted((leg for leg in j.legs.all() if not leg.void_reason), key=lambda x: x.sequence)
    dates = actual_days(j)
    pending = j.sea_change or (j.air_plan and not j.eta)
    part = None
    air = None
    if detail and j.stage != Stage.CANCELLED:
        air = flights(j)
        if air:
            pending |= air["phase"] != "confirmed"
        if j.mode in ("ocean", "river", "multimodal"):
            part = (
                j.sea_parts.filter(active=True, booking__consol_id=j.consol_id)
                .select_related("booking__consol")
                .first()
            )
            if part and part.booking.state == "confirmed":
                pending |= changed(part.booking)
    etd, eta = planned(j, legs, pending)
    alerts = [
        k for k in ("trucking_hold", "sea_claim", "air_issue", "delivery_review") if getattr(j, k)
    ]
    if pending and j.stage not in FINISHED:
        alerts.append("recheck")
    data = dict(
        id=j.pk,
        number=j.number,
        mode=j.mode,
        direction=j.direction,
        origin=j.origin,
        destination=j.destination,
        requires_boxes=j.equipment in CONTAINERS,
        stage=j.stage,
        reference=j.reference,
        house=j.hbl,
        master=j.consol.mbl if j.consol_id and j.direct else "",
        pieces=j.packages,
        etd=etd,
        eta=eta,
        alerts=alerts,
        arrived=dates.get(Stage.ARRIVED),
        delivered=dates.get(Stage.DELIVERED),
        departed=dates.get(Stage.DEPARTED),
    )
    if detail:
        disclose = not pending and j.stage not in (Stage.CANCELLED, Stage.DRAFT)
        path = itinerary(j.direction)
        if j.stage in (Stage.CANCELLED, Stage.UNDELIVERED):
            path = [k for k in path if k in dates] + [j.stage]
        scope = outturn.case(j)
        handovers = j.carrier_orders.filter(state__in=("accepted", "moving", "hold", "done"))
        if scope and (last := outturn.destination(j)) and not outturn.aligned(last, scope):
            handovers = handovers.exclude(pk=last.pk)
        data.update(
            approved_pieces=scope.contents["packages"]
            if scope and scope.verified and scope.state != "undelivered"
            else None,
            signed_pieces=scope.contents["packages"]
            if scope and scope.state == "delivered"
            else None,
            version=j.version,
            direct=j.direct,
            kg=str(j.weight) if j.weight is not None else None,
            cbm=str(j.volume) if j.volume is not None else None,
            milestones=[
                dict(stage=k, day=dates.get(k)) for k in path if k != "draft" or j.stage == "draft"
            ],
            air=batches(air),
            units=units(j, part),
            service=" ".join((j.consol.vessel, j.consol.voyage)).strip()
            if j.consol_id and not pending and not air and etd
            else "",
            legs=[
                dict(
                    mode=leg.mode,
                    origin=leg.origin,
                    destination=leg.destination,
                    depart=leg.depart_at if disclose else None,
                    arrive=leg.arrive_at if disclose else None,
                    departed=leg.departed_at,
                    arrived=leg.arrived_at,
                )
                for leg in legs
            ],
            handovers=list(
                handovers.order_by("ready_at").values(
                    "mode",
                    "purpose",
                    "collected_at",
                    "received_at",
                    "received",
                    "state",
                    "incident",
                    "forecast",
                )
            ),
        )
    return data


class Tracking(ClientEndpoint):
    scopes = ("track",)

    def get(self, request, pk=None):
        data = request.query_params
        rows = with_facts(request, published(request))
        if pk is not None:
            return Response(item(get_object_or_404(rows, pk=positive_id(pk)), detail=True))
        for key, choices in (
            ("mode", Mode.values),
            ("direction", Direction.values),
            ("stage", Stage.values),
        ):
            if value := read(data, key, choices):
                rows = rows.filter(**{key: value})
        rows = find(rows, read(data, "q")).order_by("-updated_at", "-pk")
        return Response(page(data, rows, item, VIEWS))

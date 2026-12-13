# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read-only commercial handover and progress against the requested arrival date."""

from datetime import date

from django.utils import timezone

from ..air.timetable import facts
from ..models import Shipment, Stage
from ..movement import CONTAINERS, next_step


def status(job):
    if not job.quote_id:
        return None
    q = job.quote
    dates = {e.stage: e.occurred_on for e in job.milestones.all()}
    last = max(
        (v for v in job.legs.all() if not v.void_reason), key=lambda r: r.sequence, default=None
    )
    planned = job.consol.eta if job.consol_id else None
    basis = "consol" if planned else ""
    air = facts(job)
    if air:
        planned = air["eta"]
        basis = "air_" + air["phase"]
    elif last and last.destination == job.destination:
        planned = timezone.localdate(last.arrive_at)
        basis = "leg"
    arrived = dates.get(Stage.ARRIVED)
    target = q.timing.get("requested")
    result = ""
    delta = None
    if job.stage == Stage.CANCELLED:
        result = "cancelled"
    elif target:
        deadline = date.fromisoformat(target)
        if arrived:
            delta = (arrived - deadline).days
            result = "late" if delta > 0 else "met"
        elif timezone.localdate() > deadline:
            result = "unverified"
        elif planned:
            result = "risk" if planned > deadline else "on_track"
        else:
            result = "pending"
    return dict(
        id=job.pk,
        number=job.number,
        stage=job.stage,
        mode=job.mode,
        direction=job.direction,
        requires_boxes=job.equipment in CONTAINERS,
        next=next_step(job),
        enquiry=q.enquiry_id,
        estimated=q.timing.get("estimated"),
        requested=target,
        planned=planned,
        basis=basis,
        arrived=arrived,
        delivered=dates.get(Stage.DELIVERED),
        result=result,
        delta=delta,
    )


def tracing(req, mail):
    path = (
        Shipment.objects.filter(workspace=req.workspace, quote__enquiry=mail)
        .select_related("quote", "consol")
        .first()
    )
    quote_history = []
    if req.commercial:
        rows = (
            mail.quotes.select_related("publication")
            .defer("publication__presentation")
            .order_by("-pk")
        )
        for q in rows:
            receipt = getattr(q, "publication", None)
            quote_history.append(
                dict(
                    id=q.pk,
                    number=q.number,
                    version=q.version,
                    carrier=q.carrier,
                    valid_until=q.valid_until,
                    state=q.state,
                    decision=receipt.status if receipt else None,
                    changed=q.enquiry_edition != mail.edition,
                    predecessor=q.predecessor_id,
                )
            )
    return dict(shipment=status(path) if path else None, quotes=quote_history)

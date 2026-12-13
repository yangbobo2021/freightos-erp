# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A shared event is evidence for the other office, never its own stage transition."""

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import OPERATIONS, Conflict, Scoped, next_number, positive_id, record_event, revise
from ..models import Milestone, Stage
from .authority import require_active, status
from .mailbox import detail, locked
from .models import ExchangeEvent
from .views import evidence

SHARED = (
    Stage.BOOKED,
    Stage.LOADED,
    Stage.CLEARED,
    Stage.DEPARTED,
    Stage.ARRIVED,
    Stage.RELEASED,
    Stage.DELIVERED,
    Stage.CANCELLED,
)


def updates(x):
    return (
        ExchangeEvent.objects.filter(house__transfer=x)
        .select_related("house__source")
        .order_by("pk")
    )


def feedback(req, x, out):
    events = []
    for e in updates(x):
        events.append(
            {
                "notice": e.notice,
                "source": e.house.source.number,
                "stage": e.stage,
                "day": e.day,
                "zone": e.zone,
                "sent": e.sent,
                "checked": e.checked,
            }
        )
    available = []
    if not out and x.current and req.member.role in OPERATIONS and status(x.link) == "active":
        houses = {
            h.arrival_id: h for h in x.houses.select_related("source", "arrival") if h.arrival_id
        }
        options = (
            Milestone.objects.filter(
                workspace=req.workspace, shipment_id__in=houses, stage__in=SHARED
            )
            .exclude(pk__in=updates(x).values("milestone_id"))
            .order_by("pk")
        )
        for m in options:
            house = houses[m.shipment_id]
            available.append(
                {
                    "id": m.pk,
                    "source": house.source.number,
                    "job": house.arrival.number,
                    "stage": m.stage,
                    "day": m.occurred_on,
                }
            )
    return {"events": events, "options": available}


def send(req, x, proof):
    if not x.current:
        raise Conflict("请从最新版本回传。")
    require_active(x.link, x.mode, ["progress"])
    m = get_object_or_404(
        Milestone,
        workspace=req.workspace,
        pk=positive_id(req.data.get("milestone")),
        stage__in=SHARED,
    )
    h = get_object_or_404(x.houses, arrival_id=m.shipment_id)
    if updates(x).filter(milestone=m).exists():
        raise Conflict("该实际节点已回传。")
    e = ExchangeEvent.objects.create(
        house=h,
        milestone=m,
        notice=next_number(req.workspace, "UP"),
        stage=m.stage,
        day=m.occurred_on,
        zone=req.workspace.time_zone,
    )
    record_event(
        req,
        x,
        "transfer_update",
        x.receipt,
        notice=e.notice,
        stage=e.stage,
        source=h.source.number,
        job=m.shipment.number,
        evidence=proof,
    )


def check(req, x, proof):
    notice = req.data.get("notice")
    e = get_object_or_404(updates(x), notice=notice if isinstance(notice, str) else "")
    if e.checked:
        raise Conflict("已核对此项回传。")
    e.checked = timezone.now()
    e.save(update_fields=["checked"])
    record_event(
        req,
        x,
        "transfer_checked",
        notice=e.notice,
        stage=e.stage,
        day=e.day,
        job=e.house.source.number,
        evidence=proof,
    )


class Progress(Scoped, APIView):
    write_roles = OPERATIONS

    def post(self, request, pk, decision):
        if decision not in ("send", "check"):
            raise Conflict("请指定回传或核对。")
        x = locked(request, pk, incoming=decision == "send")
        if x.state != "accepted" or "progress" not in x.payload["fields"]:
            raise Conflict("当前交接未授权回传或尚未接收。")
        action = send if decision == "send" else check
        action(request, x, evidence(request))
        revise(x)
        return Response(detail(request, x, True))

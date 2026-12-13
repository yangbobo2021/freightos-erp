# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A driver's field kit uses the same contracts and transition handlers as online work."""

from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import Scoped, check_version, positive_id, record_event, require
from ..boards.base import resolve
from ..boards.forms import pair
from ..boards.freight import amount_text as num
from ..boards.freight import ensure
from ..models import Role
from . import dispatch, places, routing
from .plans import RUNS

ACTIONS = ("arrive", "work", "handover", "leave", "report", "interrupt")


def point(x):
    order = x.order
    return dict(
        sequence=x.sequence,
        site=x.place.code,
        name=x.place.name,
        address=x.place.address,
        note=x.place.instructions,
        kind=x.kind,
        label=pair(routing.STOPS[x.kind]),
        order=order.number if order else "",
        instructions=order.instructions if order else "",
        goods=order.goods if order else "",
        expected=x.expected,
        pieces=x.packages,
        state=x.state,
        slot=[places.at(x.place, t) for t in dispatch.allowance(x)] if order else [],
        appointment=x.appointment
        or (order.pickup_ref if x.kind == "pickup" else order.delivery_ref)
        if order
        else x.appointment,
        destination=bool(x.road_id),
        km=num(x.meter),
    )


class DriverKit(Scoped, APIView):
    extension = "road"
    station_access = True
    write_roles = (Role.DRIVER,)

    def get(self, request, pk):
        require(request, self.write_roles)
        b = resolve(request, RUNS)
        r = b.obj(positive_id(pk))
        ensure(r.state == "active" and r.shift.state == "active", "仅支持已出发的在途任务。")
        stops = [s for s in dispatch.timeline(r) if s.state != "void"]
        prev = next((s for s in reversed(stops) if s.sequence < r.current), None)
        forms = {}
        for action in ACTIONS:
            cmd = b.commands[action]
            forms[action] = dict(**cmd.public(), fields=[f.public() for f in cmd.inputs(b, r)])
        return Response(
            dict(
                protocol=1,
                run=r.pk,
                number=r.number,
                version=r.version,
                plate=r.shift.power.registration,
                workspace=request.workspace.pk,
                company=request.workspace.name,
                user=request.user.pk,
                member=request.member.pk,
                operator=request.user.username,
                at=timezone.now(),
                earliest=max(r.last_at, r.shift.last_at),
                km=num(prev.meter if prev else r.opening),
                stops=[point(x) for x in stops if x.sequence >= r.current],
                forms=forms,
            )
        )

    def post(self, request, pk, member=None, action=None):
        require(request, self.write_roles)
        ensure(
            action in ACTIONS and request.headers.get("Idempotency-Key"),
            "请确认补传动作及唯一标识。",
        )
        ensure(member == request.member.pk, "请由原司机登录补传。")
        b = resolve(request, RUNS)
        r = b.obj(positive_id(pk))
        check_version(request, r)
        reply = b.perform(b.action(action, r), r)
        log = r.events.filter(actor=request.member).order_by("-pk").first()
        record_event(request, r, "field_sync", event=log.number, operation=action)
        return Response(
            dict(version=reply["version"], number=r.number, event=log.number, at=reply["at"])
        )

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Capacity decisions are advisory until the responsible operator supplies each receipt."""

from datetime import datetime

from django.core import signing
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import (
    Conflict,
    Scoped,
    check_version,
    next_number,
    record_event,
    require,
    scoped,
)
from ..boards.base import resolve
from ..boards.freight import canonical_digest
from ..dispatches.service import job_changed
from ..models import Shipment
from ..report_read import consistent_read
from . import disruption, planner, recovery
from .allocation import MAX_BOOKINGS
from .common import PLANNING, demand
from .models import AirRecovery, Flight

SALT = "air.recovery.v1"
LIFETIME = 900


def context(req, flight):
    return [
        req.workspace.pk,
        req.member.pk,
        req.member.version,
        req.member.role,
        flight.pk,
        flight.version,
    ]


def ticket(req, flight, filters, proposal, selected):
    return signing.dumps(
        dict(
            actor=context(req, flight),
            criteria=filters,
            at=proposal["window"]["earliest"],
            indices=sorted(selected.items()),
            status=proposal["status"],
            digest=canonical_digest(proposal),
        ),
        salt=SALT,
        compress=True,
    )


def verify(req, flight, key):
    try:
        data = signing.loads(key, salt=SALT, max_age=LIFETIME)
    except (signing.BadSignature, ValueError) as error:
        raise Conflict("联合改配方案已过期或有变化，请重新计算。") from error
    if data["actor"] != context(req, flight):
        raise Conflict()
    plan, _ = recovery.build(
        flight,
        data["criteria"],
        datetime.fromisoformat(data["at"]),
        verify=(dict(data["indices"]), data["status"]),
    )
    if data["digest"] != canonical_digest(plan):
        raise Conflict("订舱、交期、时刻或余舱已变化，请重新核算。")
    return plan, data["digest"]


class Approval(serializers.Serializer):
    booking = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    operation = serializers.ChoiceField(choices=("replace", "check"))
    evidence = serializers.CharField(max_length=300)
    accept_late = serializers.BooleanField(default=False)
    accept_carrier = serializers.BooleanField(default=False)


class Decision(serializers.Serializer):
    ticket = serializers.CharField(max_length=8000)
    approvals = Approval(many=True, min_length=1, max_length=MAX_BOOKINGS)
    checked = serializers.BooleanField()

    def validate_approvals(self, items):
        demand(len({i["booking"] for i in items}) == len(items), "请勿重复选择同一笔订舱。")
        return items


def apply_line(board, row, d):
    req = board.req
    item = board.obj(row["id"])
    if item.version != row["version"] or not item.review:
        raise Conflict()
    action = d["operation"]
    board.action(action, item)
    values = dict(evidence=d["evidence"])
    if action == "check":
        board.check(item, values)
    else:
        # Fetch actual inventory after each preceding commitment. The
        # joint plan never depends on another booking releasing a seat.
        refs = row["choice"]["flights"]
        flights = Flight.objects.filter(workspace=req.workspace).in_bulk(refs)
        if set(flights) != set(refs):
            raise Conflict()
        board.replace(
            item,
            dict(
                values,
                flights=[{"flight": flights[i]} for i in refs],
                recorded=False,
                min_transfer=item.min_transfer,
                snapshot="",
            ),
        )
    updated = planner.active_hops(board.obj(item.pk))
    ids = [h.flight_id for h in updated if not h.depart]
    if ids != row["choice"]["flights"]:
        raise Conflict()
    record_event(
        req,
        item,
        action,
        item.number,
        summary=dict(
            evidence=d["evidence"],
            version=item.version,
            origin=recovery.ALGORITHM,
        ),
    )
    return dict(d, version=item.version, number=item.number, segments=ids, state=item.state)


def post(req, flight):
    form = Decision(data=req.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    demand(req.data.get("checked") is True, "请确认已逐项核对联合改配范围与订舱依据。")
    plan, digest = verify(req, flight, d["ticket"])
    board = resolve(req, "air-bookings")
    chosen = {r["id"]: r for r in plan["rows"] if "choice" in r}
    selection = []
    for entry in d["approvals"]:
        row = chosen.get(entry["booking"])
        if not row or entry["operation"] != row["choice"]["operation"]:
            raise Conflict("请仅确认本次已核对的改配或保留安排。")
        if row["choice"]["late_days"]:
            demand(entry["accept_late"], "预计抵达晚于客户交期，请单独核实并确认。")
        if row["choice"]["new_carrier"]:
            demand(entry["accept_carrier"], "涉及其他承运人，请核对联运和改配凭据。")
        selection.append((row, entry))
    done = [apply_line(board, row, entry) for row, entry in selection]
    jobs = {j["shipment"] for row, _ in selection for j in row["loads"]}
    for j in Shipment.objects.filter(workspace=req.workspace, pk__in=jobs):
        job_changed(req, j)
    change = AirRecovery.objects.create(
        workspace=req.workspace,
        actor=req.member,
        number=next_number(req.workspace, "ARC"),
        flight=flight,
        proposal=plan,
        decisions=done,
        digest=digest,
    )
    record_event(
        req,
        change,
        "recovery",
        change.number,
        flight=flight.number,
        digest=digest,
        bookings=[line["number"] for line in done],
    )
    return dict(id=change.pk, number=change.number, decisions=done)


def brief(item):
    return dict(
        id=item.pk,
        number=item.number,
        at=item.created_at,
        actor=item.actor.user.username,
        decisions=item.decisions,
        flight=item.flight_id,
        digest=item.digest,
    )


class Recovery(Scoped, APIView):
    write_roles = PLANNING

    @consistent_read
    def get(self, request, pk):
        require(request, PLANNING)
        flight = scoped(request, Flight, pk)
        history = AirRecovery.objects.filter(
            workspace=request.workspace, flight=flight
        ).select_related("actor__user")
        if entry := request.query_params.get("record"):
            record = scoped(request, history, entry)
            return Response(dict(brief(record), proposal=record.proposal))
        rows = [
            disruption.detail(order, tasks) for order, tasks in disruption.waiting(flight).values()
        ]
        page = serializers.IntegerField(min_value=1, max_value=1000000).run_validation(
            request.query_params.get("page", 1)
        )
        start = (page - 1) * 20
        return Response(
            dict(
                flight=disruption.service(flight),
                waiting=rows,
                history=[
                    brief(r) for r in history.order_by("-pk").defer("proposal")[start : start + 20]
                ],
                total=history.count(),
                page=page,
                limit=MAX_BOOKINGS,
            )
        )

    def post(self, request, pk):
        flight = scoped(request, Flight, pk)
        check_version(request, flight)
        return Response(post(request, flight), status=201)


class Coordinate(Scoped, APIView):
    readonly_post = True

    @consistent_read
    def post(self, request, pk):
        require(request, PLANNING)
        flight = scoped(request, Flight, pk)
        check_version(request, flight)
        search = recovery.Search(data=request.data)
        search.is_valid(raise_exception=True)
        filters = search.validated_data
        start = timezone.now().replace(microsecond=0)
        proposal, selected = recovery.build(flight, filters, start)
        return Response(
            dict(
                proposal=proposal,
                valid_seconds=LIFETIME,
                ticket=ticket(request, flight, filters, proposal, selected) if selected else "",
            )
        )

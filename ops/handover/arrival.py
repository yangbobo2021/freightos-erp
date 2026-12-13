# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import (
    OPERATIONS,
    Conflict,
    Scoped,
    check_version,
    next_number,
    positive_id,
    record_event,
    require,
    revise,
)
from ..boards.base import Board
from ..boards.freight import canonical_digest, ensure
from ..planning import seal, unseal
from ..report_read import consistent_read
from .authority import require_active
from .mailbox import detail, locked, visible
from .matches import hints
from .models import ExchangeHouse, OfficeArrival
from .projection import digest
from .review import accept_jobs, review
from .views import evidence

PURPOSE = "office-reception"


def pending(req, pk, write=False):
    require(req, OPERATIONS)
    if write:
        x = locked(req, pk, incoming=True)
    else:
        x = get_object_or_404(
            visible(req.workspace), pk=positive_id(pk), link__destination=req.workspace
        )
        if req.method == "POST":
            check_version(req, x)
    require_active(x.link, x.mode, x.payload["fields"])
    if not x.current or x.state != "sent" or x.digest != digest(x):
        raise Conflict("请重新核对最新待接收版本。")
    return x


class Suggestions(Scoped, APIView):
    @consistent_read
    def get(self, request, pk):
        x = pending(request, pk)
        return Response({"hints": hints(request.workspace, x)})


def prepare(request, x):
    d, rows = review(request, x)
    decision = {
        "method": d["method"],
        "direction": d["direction"],
        "rows": [r.summary for r in rows],
        "confirmation": any(r.summary["overlaps"] or r.summary["differences"] for r in rows),
    }
    plan = None
    if d["method"] == "air":
        from .air import prepare as air_plan

        plan = air_plan(request, x, rows, d["direction"])
    if d["method"] == "ocean":
        from .ocean import prepare as sea_plan

        plan = sea_plan(request, x, rows, d["direction"])
    if plan:
        decision["transport"] = plan.action
        decision["confirmation"] = True
    stamp = canonical_digest(
        d, decision, x.digest, x.link.version, [r.facts for r in rows], plan.facts if plan else None
    )
    return decision, stamp, rows, plan


class Preview(Scoped, APIView):
    readonly_post = True

    @consistent_read
    def post(self, request, pk):
        x = pending(request, pk)
        decision, stamp, _, _ = prepare(request, x)
        return Response({**decision, "snapshot": seal(Board(request), x, PURPOSE, stamp)})


def associate(request, x, rows, jobs, decision, proof):
    for r, j in zip(rows, jobs, strict=True):
        ensure(
            j.workspace_id == request.workspace.pk and j.customer_id == r.party.pk,
            "本地映射已变化，请重新核对。",
        )
        r.source.arrival = j
        record_event(
            request,
            j,
            "transfer_arrival",
            transfer=x.number,
            revision=x.revision,
            source=r.summary["source"],
            action_taken=r.summary["action"],
            changes=r.summary["adds"],
        )
    ExchangeHouse.objects.bulk_update([r.source for r in rows], ["arrival"])
    revise(
        x, state="accepted", answered=timezone.now(), receipt=next_number(request.workspace, "RX")
    )
    OfficeArrival.objects.create(
        workspace=request.workspace,
        transfer=x,
        actor=request.member,
        method=decision["method"],
        record=decision,
        evidence=proof,
    )
    record_event(
        request,
        x,
        "transfer_accepted",
        x.receipt,
        number=x.number,
        method=decision["method"],
        digest=x.digest,
        evidence=proof,
        local=[j.number for j in jobs],
    )


class Receive(Scoped, APIView):
    write_roles = OPERATIONS

    def post(self, request, pk):
        x = pending(request, pk, write=True)
        proof = evidence(request)
        token = request.data.get("snapshot")
        ensure(isinstance(token, str) and 0 < len(token) <= 2000, "请先预览本地接收结果。")
        expected = unseal(Board(request), x, PURPOSE, token)
        decision, stamp, rows, plan = prepare(request, x)
        if stamp != expected:
            raise Conflict("本地记录或接收计划已变化，请重新核对。")
        if decision["confirmation"]:
            ensure(request.data.get("checked") is True, "请核实预报、差异和疑似重复项。")
        jobs = plan.apply(x, rows, decision, proof) if plan else accept_jobs(request, x, rows)
        associate(request, x, rows, jobs, decision, proof)
        return Response(detail(request, x, True))

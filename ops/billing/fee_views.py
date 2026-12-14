# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Record an explanation without moving, creating or paying any money."""

import hashlib
import json

from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import (
    FINANCE,
    LEADS,
    Conflict,
    Scoped,
    check_version,
    next_number,
    positive_id,
    record_event,
    require,
    revise,
    scoped,
)
from ..models import Role, Shipment
from ..records import Pagination, text_input
from ..report_read import consistent_read
from . import clues, feecheck
from .models import FeeBasis


def stamp(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def job_for(req, pk):
    require(req, (*FINANCE, Role.AUDITOR))
    job = scoped(req, Shipment, pk)
    if job.stage not in feecheck.SIGNED:
        raise ValidationError("仅可核对已签收或已结案的单票。")
    return job


def side(params):
    return serializers.ChoiceField(choices=feecheck.SIDES).run_validation(params.get("direction"))


def declaration(x, user):
    return dict(
        id=x.pk,
        version=x.version,
        number=x.number,
        direction=x.direction,
        state=x.state,
        kind=x.kind,
        source=x.facts.get("source"),
        reason=x.reason,
        evidence=x.evidence,
        created_at=x.created_at,
        applicant=x.applicant.user.username,
        mine=x.applicant.user_id == user.pk,
        reviewer=x.reviewer.user.username if x.reviewer_id else "",
        reviewed_at=x.reviewed_at,
        opinion=x.opinion,
        revocation=x.revocation,
        revoked_at=x.revoked_at,
        revoked_by=x.revoked_by.user.username if x.revoked_by_id else "",
    )


def records(ws, job):
    return FeeBasis.objects.filter(workspace=ws, shipment=job).select_related(
        "applicant__user", "reviewer__user", "revoked_by__user"
    )


class Anchors(Scoped, APIView):
    @consistent_read
    def get(self, request, pk):
        ws = request.workspace
        job = job_for(request, pk)
        params = request.query_params
        choices = feecheck.anchors(ws, job, side(params))
        if term := params.get("q", "").strip()[:120]:
            choices = choices.filter(
                Q(bill__reference__icontains=term)
                | Q(bill__number__icontains=term)
                | Q(charge__number__icontains=term)
                | Q(charge__shipment__number__icontains=term)
                | Q(charge__party__icontains=term)
                | Q(item__icontains=term)
            )
        paging = Pagination()
        page = paging.paginate_queryset(choices, request)
        return paging.get_paginated_response(
            [dict(row, stamp=stamp(row)) for row in map(feecheck.link, page)]
        )


class Checks(Scoped, APIView):
    write_roles = FINANCE

    @consistent_read
    def get(self, request, pk):
        ws = request.workspace
        job = job_for(request, pk)
        sides = feecheck.status(ws, job)
        history = records(ws, job).order_by("-id")
        paging = Pagination()
        page = paging.paginate_queryset(history, request)
        active = [v.basis_id for v in sides.values() if v.basis_id]
        people = {v.pk: v for v in history.filter(id__in=active)}
        data = feecheck.overview(ws, sides)
        data.update(
            shipment=job.pk,
            number=job.number,
            version=job.version,
            stage=job.stage,
            clues=clues.inspect(ws, job, sides),
            active=[declaration(v, request.user) for v in people.values()],
            history=paging.get_paginated_response(
                [declaration(v, request.user) for v in page]
            ).data,
        )
        return Response(data)

    def post(self, request, pk):
        ws = request.workspace
        job = job_for(request, pk)
        check_version(request, job)
        d = request.data
        direction = side(d)
        kind = serializers.ChoiceField(choices=feecheck.EXCEPTIONS[direction]).run_validation(
            d.get("kind")
        )
        current = feecheck.status(ws, job)[direction]
        if current.count or current.basis:
            raise Conflict("该侧已有费用或待处理的计费依据，请重新核对。")
        source = None
        if kind == "combined":
            source = get_object_or_404(
                feecheck.anchors(ws, job, direction), pk=positive_id(d.get("anchor"))
            )
            if d.get("stamp") != stamp(feecheck.link(source)):
                raise Conflict("并票费用有变化，请重新选择。")
        elif d.get("anchor") or d.get("stamp"):
            raise ValidationError("只有并票计费可关联其他单票的费用。")
        x = FeeBasis.objects.create(
            workspace=ws,
            number=next_number(ws, "EX"),
            shipment=job,
            direction=direction,
            kind=kind,
            reason=text_input(request, "reason"),
            evidence=text_input(request, "evidence"),
            applicant=request.member,
            anchor=source,
            facts=feecheck.snapshot(job, current.trail, source),
        )
        record_event(
            request,
            x,
            "apply",
            shipment=job.number,
            direction=direction,
            kind=kind,
            reason=x.reason,
            evidence=x.evidence,
            source=x.facts["source"],
        )
        return Response(declaration(x, request.user), status=201)


class Review(Scoped, APIView):
    write_roles = FINANCE

    def post(self, request, pk, record):
        ws = request.workspace
        job = job_for(request, pk)
        x = get_object_or_404(records(ws, job), pk=positive_id(record))
        check_version(request, x)
        action = serializers.ChoiceField(
            choices=["approve", "return", "withdraw", "revoke"]
        ).run_validation(request.data.get("action"))
        reason = text_input(request, "reason")
        if action == "revoke":
            require(request, LEADS)
            if x.state != "approved":
                raise Conflict()
            revise(
                x,
                state="revoked",
                revocation=reason,
                revoked_by=request.member,
                revoked_at=timezone.now(),
            )
        else:
            if x.state != "pending":
                raise Conflict()
            if (action == "withdraw") != (x.applicant_id == request.member.pk):
                raise PermissionDenied("申请人可撤回，复核须由另一位财务或主管办理。")
            if action == "approve":
                fresh = feecheck.status(ws, job)[x.direction]
                if fresh.basis_id != x.pk or not fresh.current:
                    raise Conflict("计费依据已失效，请退回并重新核对。")
            state = {"approve": "approved", "return": "returned", "withdraw": "withdrawn"}[action]
            revise(
                x, state=state, reviewer=request.member, opinion=reason, reviewed_at=timezone.now()
            )
        record_event(request, x, action, shipment=job.number, direction=x.direction, reason=reason)
        return Response(declaration(x, request.user))

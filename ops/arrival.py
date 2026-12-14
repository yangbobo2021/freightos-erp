# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Review and amend customer instructions independently of prices and purchased capacity."""

from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from .access import DESK, record_event, revise
from .commitments import terms
from .models import Audit, Shipment, Stage
from .movement import reached
from .records import ensure_open


class Instruction(serializers.Serializer):
    date = serializers.DateField(allow_null=True)
    evidence = serializers.CharField(max_length=300)


def locked(job):
    return (
        job.stage in Stage.terminal()
        or reached(job, Stage.ARRIVED)
        or any(e.stage == Stage.ARRIVED for e in job.milestones.all())
    )


def amend(request, job):
    ensure_open(job)
    if locked(job):
        raise ValidationError("已有到达记录，请保留原到达要求。")
    form = Instruction(data=request.data)
    form.is_valid(raise_exception=True)
    value = form.validated_data["date"]
    if value == job.requested_on:
        raise ValidationError("补充要求未变化，请核对日期。")
    if value and job.ready_on and value < job.ready_on:
        raise ValidationError("补充到达要求不能早于货好日。")
    old = job.requested_on
    revise(job, requested_on=value)
    record_event(
        request,
        job,
        "arrival_term",
        before=old,
        after=value,
        evidence=form.validated_data["evidence"],
    )


def details(request, job: Shipment):
    days = terms(job)
    order = getattr(job, "client_order", None) if job.accepted_due else None
    history = (
        Audit.objects.filter(
            workspace=request.workspace, resource="shipment", target=job.pk, action="arrival_term"
        )
        .select_related("user")
        .order_by("-id")
    )
    limit = 50
    entries = list(history[: limit + 1])
    return dict(
        id=job.pk,
        number=job.number,
        version=job.version,
        ready_on=job.ready_on,
        editable=request.member.role in DESK and not locked(job),
        terms=days,
        deadline=min(filter(None, days.values()), default=None),
        booking=dict(id=order.pk, number=order.number, revision=order.revision)
        if order and order.workspace_id == request.workspace.pk
        else None,
        quote=job.quote.number if days["quote"] else "",
        more=len(entries) > limit,
        history=[
            dict(
                id=row.pk,
                at=row.created_at,
                actor=row.user.get_username() if row.user_id else "",
                before=row.changes["before"],
                after=row.changes["after"],
                evidence=row.changes["evidence"],
            )
            for row in entries[:limit]
        ],
    )

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Only deliberate operator reports count as effort. Elapsed task time is a separate metric."""

from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.exceptions import PermissionDenied, ValidationError

from ..access import LEADS, STAFF, Conflict, record_event, require, revise
from ..actions.definition import check_keys
from ..models import Role
from .models import JobEffort

PROCESSES = {
    "intake": "委托与识别|Intake and extraction",
    "pricing": "比价与报价|Rating and quote",
    "booking": "订舱与运输|Booking and movement",
    "documents": "单证与复核|Document review",
    "exceptions": "异常跟进|Exceptions",
    "delivery": "交付与签收|Delivery and proof",
    "finance": "对账及结算|Reconciliation and settlement",
    "other": "其他单票操作|Other shipment work",
}
MANAGERS = (*LEADS, Role.AUDITOR)


class Log(s.Serializer):
    reference = s.UUIDField()
    process = s.ChoiceField(choices=tuple(PROCESSES))
    worked_on = s.DateField()
    assisted = s.BooleanField()
    minutes = s.IntegerField(min_value=1, max_value=1440)
    basis = s.CharField(max_length=240)


class Void(s.Serializer):
    entry = s.IntegerField(min_value=1, max_value=2**63 - 1)
    revision = s.IntegerField(min_value=1, max_value=2**31 - 1)
    reason = s.CharField(max_length=240)


def read(req, job):
    require(req, (*STAFF, Role.AUDITOR))
    all_staff = req.member.role in MANAGERS
    qs = JobEffort.objects.filter(workspace=req.workspace, shipment=job)
    if not all_staff:
        qs = qs.filter(actor=req.member)
    rows = []
    for x in qs.select_related("actor__user").order_by("-worked_on", "-pk"):
        rows.append(
            dict(
                id=x.pk,
                version=x.version,
                worked_on=x.worked_on,
                process=x.process,
                assisted=x.assisted,
                minutes=x.minutes,
                actor=x.actor.user.get_full_name() or x.actor.user.username,
                basis=x.basis,
                void_reason=x.void_reason,
                can_void=not x.void_reason
                and (x.actor_id == req.member.pk or req.member.role in LEADS),
            )
        )
    return dict(
        job=job.pk,
        version=job.version,
        scope="all" if all_staff else "own",
        processes={k: v.split("|") for k, v in PROCESSES.items()},
        minutes=sum(x["minutes"] for x in rows if not x["void_reason"]),
        rows=rows,
    )


def log(req, job):
    require(req, STAFF)
    check_keys(req.data, Log().fields)
    data = Log().run_validation(req.data)
    if data["worked_on"] > timezone.localdate():
        raise ValidationError("不能记录未来的实际工时。")
    active = JobEffort.objects.filter(workspace=req.workspace, actor=req.member)
    if active.filter(reference=data["reference"]).exists():
        raise Conflict()
    used = (
        active.filter(worked_on=data["worked_on"], void_reason="").aggregate(total=Sum("minutes"))[
            "total"
        ]
        or 0
    )
    if used + data["minutes"] > 1440:
        raise ValidationError("单人当日人工用时不能超过二十四小时。")
    entry = JobEffort.objects.create(
        workspace=req.workspace, shipment=job, actor=req.member, **data
    )
    record_event(
        req,
        entry,
        "effort_log",
        job.number,
        shipment=job.pk,
        process=entry.process,
        minutes=entry.minutes,
        assisted=entry.assisted,
        reason=entry.basis,
    )
    return dict(id=entry.pk, version=entry.version, shipment=job.pk, minutes=entry.minutes)


def void(req, job):
    require(req, STAFF)
    check_keys(req.data, Void().fields)
    data = Void().run_validation(req.data)
    item = get_object_or_404(JobEffort, workspace=req.workspace, shipment=job, pk=data["entry"])
    if item.actor_id != req.member.pk and req.member.role not in LEADS:
        raise PermissionDenied()
    if item.version != data["revision"] or item.void_reason:
        raise Conflict()
    revise(item, voided_by=req.member, void_reason=data["reason"])
    record_event(req, item, "effort_void", job.number, shipment=job.pk, reason=item.void_reason)
    return dict(id=item.pk, version=item.version, shipment=job.pk, void=True)

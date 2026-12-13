# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read-only manager inspection, evaluated again by the shipment transition."""

from itertools import chain

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .access import LEADS, require
from .boards.base import route
from .localization import english, error_fields
from .models import Stage
from .transport import settlement_checks, stage_checks, verify_day

AREAS = {
    "air": ("空运放货", "Air release", "air-files"),
    "operator": ("关联业务", "Related operations", ""),
    "sea": ("海运交接", "Ocean handover", "ocean-bookings"),
    "dossiers": ("交单与证明", "Documents and certificates", "dossiers"),
    "hubs": ("中转交接", "Transfers", "hub-plans"),
    "controls": ("合规复核", "Compliance review", "screenings"),
    "advance": ("预申报", "Advance reporting", "advance-reports"),
    "care": ("服务工单", "Service cases", "service-cases"),
    "notices": ("通知回执", "Notice receipts", "dispatch-notices"),
    "submissions": ("客户补件", "Customer submissions", "client-papers"),
    "packing": ("装载计划", "Packing plans", "packing-plans"),
    "carriage": ("承运委托", "Carrier orders", "carrier-orders"),
    "brokerage": ("报关委托", "Brokerage", "broker-cases"),
    "funds": ("预收预付", "Advances", ""),
    "charges": ("费用核销", "Settlement", ""),
    "containers": ("还箱", "Equipment returns", ""),
    "tasks": ("待办", "Tasks", ""),
    "documents": ("单证复核", "Document review", ""),
    "day": ("业务日期", "Milestone dates", ""),
}


def destination(job, area):
    page = f"/shipments/{job.pk}"
    if area in ("charges", "containers", "tasks", "documents"):
        return f"{page}?tab={area}"
    if area == "funds":
        return f"/funds?shipment={job.pk}"
    panel = AREAS[area][2]
    if area == "dossiers" and not job.dossiers.exclude(state="void").exists():
        panel = "certificates"
    return f"{route(panel)}?shipment={job.pk}" if panel else page


def details(value):
    if isinstance(value, dict):
        return " · ".join(f"{k} {details(v)}" for k, v in value.items())
    if isinstance(value, (tuple, list)):
        return " · ".join(map(details, value))
    return str(value)


def inspect(request, job):
    require(request, LEADS)
    day = timezone.localdate()
    issues = []
    result = dict(
        day=day, number=job.number, version=job.version, stage=job.stage, issues=issues, ready=False
    )
    if job.stage != Stage.DELIVERED:
        return result

    checks = chain(
        stage_checks(job, Stage.CLOSED, day),
        settlement_checks(job),
        [("day", lambda: verify_day(job, day))],
    )
    for key, check in checks:
        try:
            check()
        except ValidationError as error:
            issues.append(
                dict(
                    key=key,
                    label=AREAS[key][int(english())],
                    reason=details(error_fields(error.detail)),
                    to=destination(job, key),
                )
            )
    result["ready"] = not issues
    return result

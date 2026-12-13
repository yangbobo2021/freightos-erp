# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read-only, per-date checks on the very next transport event."""

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from . import closeout, product
from .access import LEADS, OPERATIONS, require
from .boards.base import BOARDS, INTERNAL
from .localization import english, error_fields
from .models import Stage
from .movement import next_step
from .transport import milestone_checks, stage_roles, verify_day

AREAS = {
    **closeout.AREAS,
    "air": ("航空档案", "Air file", "air-files"),
    "booking": ("集运与凭据", "Consolidation and reference", ""),
    "commodity": ("品名与件重", "Commodity and quantities", ""),
    "equipment": ("在用货柜", "Active containers", ""),
    "cargo": ("货物明细", "Cargo lines", ""),
    "legs": ("运输分段", "Transport legs", ""),
    "waybill": ("主分单", "Transport documents", ""),
    "credit": ("信用条件", "Credit review", ""),
}


def issue(request, job, key, error):
    role = request.member.role
    ws = request.workspace
    lang = int(english())
    label = AREAS[key][lang]
    reason = closeout.details(error_fields(error.detail))
    page = f"/shipments/{job.pk}"
    to, edit = "", False
    if key == "credit":
        if request.commercial:
            to = f"/credit?customer={job.customer_id}"
    elif key in ("booking", "commodity", "waybill"):
        if key == "waybill" and job.consol_id and not job.consol.mbl:
            to = f"/consols/{job.consol_id}"
        else:
            to = page
            edit = role in OPERATIONS
    elif key in ("cargo", "legs", "equipment"):
        tab = "containers" if key == "equipment" else key
        to = f"{page}?tab={tab}"
    elif key == "operator":
        if role not in LEADS or set(ws.retained_extensions) - set(ws.extensions):
            reason = ("请联系主管核对关联业务。", "Ask a manager to review the related work.")[lang]
    elif AREAS[key][2]:
        target = closeout.destination(job, key)
        slug = target.split("/")[2].split("?")[0]
        board = BOARDS.get(slug)
        if (
            board
            and product.permitted(ws, board)
            and role in board.read
            and "shipment" in board.filters
        ):
            to = target
        else:
            reason = (
                "请联系有权限的同事核对相关凭据。",
                "Ask an authorized colleague to check the records.",
            )[lang]
    return dict(key=key, label=label, reason=reason, to=to, edit=edit)


def inspect(request, job, day=None):
    require(request, INTERNAL)
    day = day or timezone.localdate()
    target = next_step(job)
    roles = stage_roles(target) if target else ()
    allowed = request.member.role in roles
    result = dict(
        day=day,
        number=job.number,
        version=job.version,
        stage=job.stage,
        target=target,
        roles=roles,
        allowed=allowed,
        ready=False,
        issues=[],
    )
    if not target:
        return dict(result, state="final")
    if target == Stage.CLOSED:
        if not allowed:
            return dict(result, state="manager")
        return dict(result, state="closeout", **closeout.inspect(request, job, day))

    for key, check in milestone_checks(job, target, day):
        try:
            check()
        except ValidationError as error:
            result["issues"].append(issue(request, job, key, error))
    try:
        verify_day(job, day, target)
    except ValidationError as error:
        result["issues"].append(issue(request, job, "day", error))
    return dict(result, state="active", ready=not result["issues"])

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read-only, per-date checks on the very next transport event."""

import hashlib
import json
from datetime import date

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from . import closeout, product
from .access import LEADS, OPERATIONS, STAFF, Conflict, require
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
    if request.member.role in STAFF and result["issues"]:
        attach_tasks(request, job, day, result["issues"])
    return dict(result, state="active", ready=not result["issues"])


# Share a source with existing job suggestions for the same action.
MATCH = {"booking": "booking", "equipment": "equipment", "commodity": "cargo", "waybill": "bills"}


def task_source(key):
    return "issue-" + MATCH.get(key, "step-" + key)


def attach_tasks(request, job, day, issues):
    pending, previous = {}, {}
    for task in job.tasks.all():
        if not task.source.startswith("issue-"):
            continue
        if not task.completed_at:
            pending[task.source] = task.pk
        previous[task.source] = max(task.pk, previous.get(task.source, 0))
    for row in issues:
        if row["key"] in ("day", "operator"):
            continue
        source = task_source(row["key"])
        row["task"] = pending.get(source)
        if row["task"]:
            continue
        evidence = [
            request.workspace.pk,
            request.member.pk,
            request.member.role,
            job.pk,
            job.version,
            job.stage,
            str(day),
            str(timezone.localdate()),
            previous.get(source),
            row["key"],
            row["reason"],
            row["to"],
        ]
        digest = hashlib.sha256(json.dumps(evidence, ensure_ascii=False).encode()).hexdigest()
        row["checkpoint"] = day.isoformat() + "." + digest


def verify_assignment(request, job, marker, owner):
    if not isinstance(marker, str) or len(marker) != 75 or marker[10] != ".":
        raise ValidationError("请从单票重新核对节点后交办。")
    try:
        day = date.fromisoformat(marker[:10])
    except ValueError as error:
        raise ValidationError("请从单票重新核对节点后交办。") from error
    if not owner or owner.role not in STAFF or not owner.active or not owner.user.is_active:
        raise ValidationError("请选择可以办理跟进的在岗员工。")
    latest = inspect(request, job, day)
    for row in latest["issues"]:
        if row.get("checkpoint") == marker:
            return task_source(row["key"])
    raise Conflict("节点依据已变化或已有跟进任务，请重新核对。")

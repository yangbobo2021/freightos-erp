# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Review and apply changes to one consolidation and all its affected shipments."""

import hashlib
import json
import re
import unicodedata
from datetime import date

from django.core.signing import Signer
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .access import (
    OPERATIONS,
    Conflict,
    Scoped,
    check_version,
    next_number,
    record_event,
    require,
    revise,
    scoped,
)
from .localization import message as localized
from .models import Audit, Consol, Milestone, Stage, Task
from .records import text_input
from .sea import sailing
from .sea.planning import due

LABELS = {
    "cutoff": r"cut[\s-]?off|截关(?:日[期]?|时间)?",
    "etd": r"ETD|预计(?:离港|开船)(?:日期|时间)?",
    "eta": r"ETA|预计(?:抵港|到港)(?:日期|时间)?",
}
DAY = r"(?<!\d)(20\d{2})[\-./年](\d{1,2})[\-./月](\d{1,2})(?!\d)"
BOUNDARY = r"(?<![a-zA-Z])(" + "|".join(LABELS.values()) + r")(?![a-zA-Z])"
LABEL_PATTERN = re.compile(BOUNDARY, re.I)
MBL = re.compile(r"(?<!\w)(?:M/?B/?L(?:\s*NO\.?)?|主单号)\s*[:#=]\s*([A-Z0-9/_-]{2,48})", re.I)
NAMES = {"etd": "ETD", "eta": "ETA", "cutoff": "Cut-off", "vessel": "Vessel", "voyage": "Voyage"}


def extract_dates(source, overrides):
    if not isinstance(overrides, dict) or any(k not in LABELS for k in overrides):
        raise ValidationError("无效的船期字段。")
    hits = {k: set() for k in LABELS}
    labels = list(LABEL_PATTERN.finditer(source))
    for i, label in enumerate(labels):
        kind = next(k for k, p in LABELS.items() if re.fullmatch(p, label[0], re.I))
        stop = labels[i + 1].start() if i + 1 < len(labels) else len(source)
        snippet = source[label.end() : min(stop, label.end() + 110)].lstrip(" :\t=-")
        for match in re.finditer(DAY, snippet.split("\n", 1)[0]):
            hits[kind].add(tuple(int(part) for part in match.groups()))
    detected = {}
    for key, dates in hits.items():
        if overrides.get(key):
            detected[key] = serializers.DateField().run_validation(overrides[key])
        elif len(dates) > 1:
            raise ValidationError(
                localized("{0} 存在多个日期，请在人工核对栏填写确认后的日期。", NAMES[key])
            )
        elif dates:
            try:
                detected[key] = date(*next(iter(dates)))
            except ValueError as error:
                raise ValidationError(
                    localized("{0} 日期无效，请人工核对。", NAMES[key])
                ) from error
    return detected


def customer_message(job, consol, changes):
    combined = " · ".join(
        f"{NAMES[key]} {row['before'] or '—'} → {row['after']}" for key, row in changes.items()
    )
    route = f"{job.origin} → {job.destination}"

    def latest(key):
        return changes[key]["after"] if key in changes else getattr(consol, key)

    service = f"{latest('vessel')} {latest('voyage')}"
    plan = f"ETD {latest('etd')} · ETA {latest('eta')}"
    if latest("cutoff"):
        plan += f" · Cut-off {latest('cutoff')}"
    combined_zh = " · ".join(
        f"{ {'vessel': '船名', 'voyage': '航次', 'cutoff': '截关'}.get(key, NAMES[key]) } {row['before'] or '—'} → {row['after']}"
        for key, row in changes.items()
    )
    message = {
        "zh": f"主题：{job.number} 船期调整通知\n\n您好，\n\n您委托的 {route} 货物（{job.number}）计划船期发生调整。\n船名航次：{service}\n{plan}\n调整内容：{combined_zh}\n\n以上为当前计划，实际时间以承运人确认为准。若影响您的交付安排，请与我们联系。\n\n顺祝商祺",
        "en": f"Subject: Schedule update for {job.number}\n\nHello,\n\nThe planned schedule has changed for shipment {job.number} ({route}).\nVessel and voyage: {service}\n{plan}\nChanges: {combined}\n\nThese dates are estimates subject to carrier confirmation. Please let us know if this affects your delivery arrangements.\n\nBest regards",
    }
    if consol.mode not in ("ocean", "river"):
        message["zh"] = message["zh"].replace("船期", "班期").replace("船名航次", "承运班次")
        message["en"] = message["en"].replace("Vessel and voyage", "Service")
    return message


def prepare(request, consol):
    notice = text_input(request, "notice", 5000)
    source = unicodedata.normalize("NFKC", notice)
    if any(code.upper() != consol.mbl.upper() for code in MBL.findall(source)):
        raise ValidationError("通知中的主单号与该集运不一致，请先核对主单。")
    manual = request.data.get("manual", {})
    if not isinstance(manual, dict) or manual.keys() - NAMES.keys():
        raise ValidationError("无效的船期字段。")
    values = extract_dates(source, {k: v for k, v in manual.items() if k in LABELS})
    replacements = sailing.replacements(consol, source, manual)
    dates = {k: values.get(k, getattr(consol, k)) for k in LABELS}
    changes = {}
    for key, new in dates.items():
        old = getattr(consol, key)
        if new != old:
            changes[key] = {
                "before": old.isoformat() if old else None,
                "after": new.isoformat(),
                "days": (new - old).days if old else None,
                "manual": bool(manual.get(key)),
            }
    for key, new in replacements.items():
        changes[key] = dict(
            before=getattr(consol, key), after=new, days=None, manual=bool(manual.get(key))
        )
    from .contracts.space import check_master

    check_master(consol, departure=dates["etd"])
    if not changes:
        raise ValidationError("未发现明确的船期或班期调整，请核对原文或人工确认。")
    if dates["eta"] < dates["etd"] or dates["cutoff"] and dates["cutoff"] > dates["etd"]:
        raise ValidationError("请核实截关、预计离港和预计到港的先后顺序。")
    jobs = list(
        consol.shipments.filter(workspace=request.workspace)
        .exclude(stage=Stage.CANCELLED)
        .select_related("owner__user", "quote")
        .prefetch_related("order_batches")
        .order_by("id")
    )
    if not jobs:
        raise ValidationError("当前无关联业务，可直接编辑集运。")
    stages = {job.stage for job in jobs}
    if stages & {Stage.CLOSED, Stage.ARRIVED, Stage.DELIVERED, Stage.RELEASED} or (
        consol.direction == "import" and Stage.CLEARED in stages
    ):
        raise ValidationError("已有到港、签收或结案业务，不能更改历史船期。")
    if Stage.DEPARTED in stages:
        if changes.keys() - {"eta"}:
            raise ValidationError("已有业务开船，仅能调整预计到港日期。")
        if Milestone.objects.filter(
            workspace=request.workspace,
            shipment__consol=consol,
            stage=Stage.DEPARTED,
            occurred_on__gt=dates["eta"],
        ).exists():
            raise ValidationError("预计到港不可早于实际开船日期。")
    if Stage.CLEARED in stages and "cutoff" in changes:
        raise ValidationError("已有放行业务，请保留原截关日期。")
    outstanding = list(
        Task.objects.filter(
            workspace=request.workspace,
            shipment__consol=consol,
            completed_at=None,
            source__startswith=f"sailing-{consol.pk}-",
        )
        .exclude(shipment__stage=Stage.CANCELLED)
        .order_by("id")
    )
    affected, bound = sailing.inspect(consol, changes)
    impacts = []
    for job in jobs:
        owner = job.owner if job.owner and job.owner.active else request.member
        deadline = due(job)
        cut = dates["cutoff"] or dates["etd"]
        impacts.append(
            {
                "id": job.pk,
                "number": job.number,
                "version": job.version,
                "stage": job.stage,
                "customer": job.customer_name,
                "ready": job.ready_on.isoformat() if job.ready_on and job.ready_on > cut else None,
                "deadline": deadline.isoformat() if deadline and deadline < dates["eta"] else None,
                "owner": owner.pk,
                "assignee": owner.user.first_name or owner.user.username,
                "draft": customer_message(job, consol, changes),
            }
        )
    preview = {
        "consol": consol.pk,
        "version": consol.version,
        "notice": notice,
        "affected": affected,
        "changes": changes,
        "today": timezone.localdate().isoformat(),
        "jobs": impacts,
        "replaces": [{"id": t.pk, "number": t.number, "version": t.version} for t in outstanding],
    }
    key = hashlib.sha256(
        json.dumps(
            [request.workspace.pk, request.member.pk, request.member.role, preview, bound],
            sort_keys=True,
        ).encode()
    ).hexdigest()
    preview["signature"] = Signer(salt="portfold.schedule").signature(key)
    return preview, dates | replacements, jobs, outstanding


class SchedulePreview(Scoped, APIView):
    readonly_post = True

    def post(self, request):
        require(request, OPERATIONS)
        consol = scoped(request, Consol, request.data.get("consol"))
        check_version(request, consol)
        return Response(prepare(request, consol)[0])


class Schedule(Scoped, APIView):
    write_roles = OPERATIONS

    def get(self, request):
        consol = scoped(request, Consol, request.query_params.get("consol"))
        events = (
            Audit.objects.filter(
                workspace=request.workspace,
                resource="consol",
                target=consol.pk,
                action="reschedule",
            )
            .select_related("user")
            .order_by("-pk")[:30]
        )
        return Response(
            [
                {
                    "id": e.pk,
                    "actor": e.user.get_username() if e.user else "",
                    "date": e.created_at,
                    **e.changes,
                }
                for e in events
            ]
        )

    def post(self, request):
        consol = scoped(request, Consol, request.data.get("consol"))
        check_version(request, consol)
        preview, dates, jobs, old = prepare(request, consol)
        if preview["signature"] != request.data.get("signature"):
            raise Conflict("改期依据或受影响业务已变更，请重新预览。")
        revise(consol, **dates)
        from .sea.guards import on_schedule

        on_schedule(request, consol)
        sailing.reconcile(request, consol, preview["changes"])
        for task in old:
            revise(
                task,
                completed_at=timezone.now(),
                resolution=f"已由 {consol.number} 第 {consol.version} 版船期替代 · Superseded",
            )
            record_event(request, task, "supersede", consol=consol.number, version=consol.version)
        rows = []
        for job, impact in zip(jobs, preview["jobs"], strict=True):
            note = " · ".join(
                f"{NAMES[k]} {row['before'] or '—'} → {row['after']}"
                for k, row in preview["changes"].items()
            )
            task = Task.objects.create(
                workspace=request.workspace,
                shipment=job,
                owner_id=impact["owner"],
                number=next_number(request.workspace, "T"),
                priority="high",
                due_on=timezone.localdate(),
                title=f"确认{'船期' if consol.mode in ('ocean', 'river') else '班期'}调整并通知客户 · {job.number}",
                notes=f"{consol.number} · {note}",
                customer_draft=impact["draft"],
                source=f"sailing-{consol.pk}-{consol.version}",
            )
            record_event(
                request,
                task,
                "auto_task",
                shipment=job.number,
                consol=consol.number,
                owner=task.owner_id,
            )
            record_event(
                request,
                job,
                "schedule_change",
                consol=consol.number,
                changes=preview["changes"],
                task=task.number,
            )
            from .dispatches.service import job_changed

            job_changed(request, job)
            rows.append(
                {
                    "id": task.pk,
                    "number": task.number,
                    "shipment": job.number,
                    "owner": task.owner_id,
                }
            )
        event = record_event(
            request,
            consol,
            "reschedule",
            notice=preview["notice"],
            changes=preview["changes"],
            tasks=rows,
            version=consol.version,
            replaces=preview["replaces"],
            affected=preview["affected"],
        )
        return Response({"id": event.pk, "version": consol.version, "tasks": rows}, status=201)

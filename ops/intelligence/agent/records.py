# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read existing domain projections. Only user selections or explicit numbers can identify a record."""

import re

from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied

from ...access import Conflict, positive_id
from ...agenda.queue import entries
from ...agenda.signals import Context as Agenda
from ...application.history import permitted
from ...assistant import job_answer, job_context, profit_lines, workspace_job
from ...foundation.roles import LEADS
from ...metrics.profit import native_profit
from ...movement import stage_words
from ...questions.router import shipment_codes
from ...questions.worklist import PREVIEW, evidence
from ...report_read import consistent_read
from .calendar import words
from .intent import REFERENCE

TASK = re.compile(r"(?<![a-z0-9])t\d{7,20}(?![a-z0-9])", re.I)
CUSTOMER = re.compile(r"(?<![a-z0-9])c\d{7,20}(?![a-z0-9])", re.I)


def chosen(ctx, kind):
    if not ctx.carry:
        return []
    selected = ctx.view.get("selected", [])
    ids = [r["id"] for r in selected if r["kind"] == kind]
    return ids if len(ids) == len(selected) else []


def shipments(ctx, q):
    codes = shipment_codes(q.text, q.en)
    if codes:
        return list(permitted(q.req, "shipments").qs.filter(number__in=codes).order_by("number"))
    keys = chosen(ctx, "shipments")
    if not keys and ctx.carry and not ctx.view.get("selected") and q.req.data.get("shipment"):
        keys = [positive_id(q.req.data["shipment"])]
    return list(permitted(q.req, "shipments").qs.filter(pk__in=keys).order_by("number"))


def missing(q):
    return q.result(
        q.t(
            "请在当前机构选中一条有权查看的记录，或提供一个完整编号。这次没有更改任何业务。",
            "Select one accessible record in this office or provide its full number. Nothing changed.",
        ),
        q.t("核对业务范围", "Check scope"),
    )


def profile(ctx, q, jobs):
    ids = chosen(ctx, "customers")
    text = words(q.text).upper()
    codes = set(CUSTOMER.findall(text))
    if len(codes) == 1 and not REFERENCE.search(text):
        where = dict(number=codes.pop())
    elif codes:
        return missing(q)
    elif len(ids) == 1 and not jobs and not REFERENCE.search(text):
        where = dict(pk=ids[0])
    elif len(jobs) == 1:
        where = dict(pk=jobs[0].customer_id)
    else:
        return missing(q)
    customer = get_object_or_404(permitted(q.req, "customers").qs, **where)
    answer = f"{customer.number} · {customer.name}"
    if customer.country:
        answer += " · " + customer.country
    answer += q.t(
        " · 有效" if customer.active else " · 已停用",
        " · Active" if customer.active else " · Inactive",
    )
    if q.req.commercial:
        answer += q.t(f" · 账期 {customer.terms_days} 天", f" · Terms {customer.terms_days} days")
    return q.result(answer, q.t("客户档案", "Customer profile"), to=f"/customers/{customer.pk}")


def matches(q, jobs):
    rows = [
        dict(
            label=job.number,
            value=f"{job.origin} → {job.destination}",
            note=stage_words(job)[q.en],
            to=f"/shipments/{job.pk}",
        )
        for job in jobs[:PREVIEW]
    ]
    count = len(jobs)
    notes = []
    if count > PREVIEW:
        notes.append(q.t(f"仅列前 {PREVIEW} 票。", f"Showing the first {PREVIEW}."))
    return q.result(
        q.t(
            f"在指定范围内找到 {count} 票可见单票。",
            f"Found {count} accessible shipments within the request.",
        ),
        q.t("按编号核对单票", "Shipment lookup"),
        rows=rows,
        notes=notes,
        shipment=jobs[0].pk if len(jobs) == 1 else None,
    )


@consistent_read
def read(ctx, q, tool):
    jobs = shipments(ctx, q)
    if tool == "get_customer_profile":
        return profile(ctx, q, jobs)
    if tool == "search_shipments":
        if not jobs and not REFERENCE.search(words(q.text)):
            return missing(q)
        return matches(q, jobs)
    if len(jobs) != 1:
        return missing(q)
    job = jobs[0]
    path = f"/shipments/{job.pk}"
    rows = []
    if tool == "analyze_profit":
        if not q.req.commercial:
            raise PermissionDenied()
        profit = native_profit(q.ws, job)
        answer = "\n".join([job.number, *profit_lines({"job_profit": profit}, q.en)])
        path += "?tab=charges"
    elif tool == "get_exceptions":
        rows = [
            evidence(q, r)
            for r in entries(Agenda(q.req, ctx.now))
            if r.get("shipment") == job.pk and r["kind"] != "task"
        ]
        answer = q.t(
            f"{job.number} 在工作台有 {len(rows)} 项待核查提醒，仅列本票关联事项。",
            f"{job.number} has {len(rows)} open action center signals linked to this job.",
        )
    else:
        job = workspace_job(q.ws, pk=job.pk)
        answer = job_answer(job_context(job, q.req), q.text, q.en, job=job)
    return q.result(
        answer,
        job.number,
        to=path,
        rows=rows[:PREVIEW],
        shipment=job.pk,
        notes=[q.t(f"仅列前 {PREVIEW} 项。", f"Showing the first {PREVIEW}.")]
        if len(rows) > PREVIEW
        else [],
    )


def prepare(ctx, q):
    # No target supplied by a model. The recipient must be chosen in the editable form.
    ids = chosen(ctx, "tasks")
    codes = set(TASK.findall(words(q.text).upper()))
    if len(codes) == 1:
        where = {"number": codes.pop()}
    elif len(ids) == 1 and not codes:
        where = {"pk": ids[0]}
    else:
        return missing(q)
    task = get_object_or_404(permitted(q.req, "tasks").qs, **where)
    if task.owner_id != q.req.member.pk and q.req.member.role not in LEADS:
        raise PermissionDenied()
    if task.completed_at or task.managed or task.team_id:
        return q.result(
            q.t(
                "已完成的任务不能交接。受控或团队任务请到源业务核对分派。",
                "Completed tasks cannot be handed over. Check assignment in the source workflow for managed or team tasks.",
            ),
            task.number,
            to=f"/tasks/{task.pk}",
        )
    if ctx.thread and ctx.thread.proposal:
        raise Conflict()
    reply = q.result(
        q.t(
            f"{task.number} 的交接草稿已准备好。请选择接手人，再预览变更。尚未转交。",
            f"Review the draft for {task.number}. Select a recipient and preview the changes. No transfer has occurred.",
        ),
        task.number,
        to=f"/tasks/{task.pk}",
    )
    ctx.draft = dict(
        op="fill",
        action="tasks.partial_update",
        target=task.pk,
        version=task.version,
        arguments={},
        purpose=q.t("核对任务交接", "Review task handover"),
    )
    return reply

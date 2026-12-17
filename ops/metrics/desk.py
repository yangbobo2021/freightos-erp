# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Peer review, actual conversion and owned work. Never infer a lost sale from internal rejection."""

from decimal import Decimal

from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from .. import product
from ..models import Audit, Quote, Stage, Task
from ..ownership.read import Book
from .definitions import (
    LANE,
    TRADE,
    Fact,
    Measure,
    Report,
    count,
    dim,
    distinct,
    extra,
    lane,
    mean,
    rate,
    who,
)


def hours(begin, end):
    if begin is None or end is None or begin > end:
        return None
    span = end - begin
    return (Decimal(span.days * 86400 + span.seconds) + Decimal(span.microseconds) / 1000000) / 3600


def quotes(ws, q):
    column = {
        "created": "created_at",
        "reviewed": "approved_at",
        "accepted": "accepted_at",
        "issued": "publication__issued_on",
        "answered": "publication__replied_on",
    }[q.by]
    external = q.by in ("issued", "answered")
    source = (
        Quote.objects.filter(workspace=ws, **q.window(column, not external))
        .select_related(
            "customer", "enquiry", "shipment", "approved_by__user", "publication__owner__user"
        )
        .defer("enquiry__original", "enquiry__body", "publication__presentation")
        .order_by("-" + column, "-pk")
    )
    book = Book(ws, timezone.now(), resources=["quote"])
    for x in source.iterator(chunk_size=300):
        job = getattr(x, "shipment", None)
        won = x.state == "won" and x.accepted_at is not None and bool(job)
        expired = x.state in ("approved", "draft") and x.valid_until < q.today
        release = getattr(x, "publication", None)
        response = release.status if release else "direct" if won else "unrecorded"
        response_label = {
            "direct": "直接转单|Direct conversion",
            "unrecorded": "未登记出具|No issue record",
            "issued": "已出具|Issued",
            "received": "已收悉|Acknowledged",
            "accepted": "已确认|Accepted",
            "change": "改价|Revision",
            "declined": "拒绝|Declined",
        }[response]
        available = x.state == "approved" and not expired and not x.source_changed
        dims = dict(
            **lane(x),
            customer_reply=dim(response, response_label),
            owner=who(
                book.accountable("quote", x.pk)
                if ("quote", x.pk) in book.held
                else release.owner
                if release
                else None
            ),
            customer=dim(x.customer_id, x.customer_snapshot.get("name") or x.customer.name),
            category=dim(x.category),
            equipment=dim(x.equipment),
            mode=dim(x.mode),
            direction=dim(x.direction),
            carrier=dim(x.carrier),
            state=dim("expired" if expired else x.state),
            reviewer=who(x.approved_by),
        )
        facts = dict(
            enquiries=(x.enquiry_id,) if x.enquiry_id else (),
            accepted=won,
            conversion=won,
            reviewed=x.approved_at is not None,
            awaiting=available and response != "accepted",
            issued=bool(release),
            unissued=not release and available,
            acknowledged=bool(release and response == "received" and available),
            agreed=response in ("direct", "accepted"),
            handover=response == "accepted" and available,
            revision=response == "change",
            client_declined=response == "declined",
            stopped=bool(release and release.abandoned_at),
            source_hold=x.state in ("draft", "approved") and x.source_changed,
            declined=x.state == "rejected",
            expired=expired,
            void=x.state == "void",
            cancelled=bool(job and job.stage == Stage.CANCELLED),
            hours=hours(x.created_at, x.approved_at),
            turnaround=hours(x.created_at, x.accepted_at),
        )
        notes = [
            extra("客户|Customer", x.customer.name, f"/customers/{x.customer_id}"),
            extra("线路|Lane", x.origin + " → " + x.destination),
            extra("有效至|Valid through", x.valid_until),
        ]
        if release:
            notes.extend(
                [
                    extra("出具日期|Issued", release.issued_on),
                    extra("客户答复|Customer reply", response_label),
                    extra("答复日|Answered", release.replied_on),
                ]
            )
        if x.enquiry_id:
            notes.append(extra("询价|Inquiry", x.enquiry.number, f"/inbox/{x.enquiry_id}"))
        if job:
            notes.append(extra("单票|Job", job.number, f"/shipments/{job.pk}"))
        yield Fact(
            getattr(release, column.split("__")[1])
            if external
            else timezone.localdate(getattr(x, column)),
            x.number,
            f"/quotes/{x.pk}",
            dims,
            facts,
            notes,
            x.enquiry.number if x.enquiry_id else "",
        )


QUOTES = Report(
    "quotes",
    "报价转化|Quote conversion",
    "以报价记录为单位，含同一询价的备选报价和已撤销版本。成交须有客户接受记录及已生成的单票。内部退回与客户拒绝分开。|Counts individual quotes, including alternatives and withdrawn offers. Conversion requires recorded customer acceptance and a job. Internal rejection is not a customer decision.",
    {
        "created": "报价建单日|Created",
        "reviewed": "审核日|Reviewed",
        "issued": "出具日|Issued",
        "answered": "客户结论日|Customer decision",
        "accepted": "成交日|Accepted",
    },
    (*TRADE, "state", "reviewer", "customer_reply", "owner"),
    (
        count("offers", "报价数|Quotes"),
        distinct("enquiries", "关联询价|Inquiries"),
        Measure("accepted", "成交报价|Converted"),
        rate(
            "conversion",
            "报价转化率|Conversion rate",
            "成交报价占所选报价记录的比例。|Converted quotes divided by selected quotes.",
        ),
        Measure("reviewed", "已审核|Reviewed"),
        Measure("awaiting", "已批待接受|Approved, awaiting acceptance"),
        Measure("issued", "登记出具|Recorded issues"),
        Measure("unissued", "待出具|Not yet issued"),
        Measure("acknowledged", "收悉待答复|Receipt acknowledged"),
        Measure("agreed", "客户同意|Confirmed incl. direct conversions"),
        Measure("handover", "已同意待转单|Agreed, awaiting conversion"),
        Measure("revision", "要求改价|Revision requests"),
        Measure("stopped", "不再改报|Repricing discontinued"),
        Measure("client_declined", "客户拒绝|Customer declined"),
        Measure("source_hold", "因补件暂停|Held for new evidence"),
        Measure("declined", "内部退回|Internally rejected"),
        Measure("expired", "过期未成交|Expired"),
        Measure("void", "已撤销|Withdrawn"),
        Measure("cancelled", "成交后取消|Jobs cancelled after acceptance"),
        mean("hours", "平均审核用时|Review time", "h"),
        mean("turnaround", "平均成交用时|Time to acceptance", "h"),
    ),
    quotes,
    "customer",
    "conversion",
    commercial=True,
)


def origin(task):
    for prefix, key, label in (
        ("sailing-", "schedule", "计划变更|Schedule change"),
        ("issue-", "issue", "异常建议|Suggested follow-up"),
        ("rule-", "rule", "业务规则|Business rule"),
        ("brief-", "brief", "智能作业|Decision"),
        ("flight-", "flight", "航班变更|Flight change"),
        ("air-incident-", "air", "空运异常|Air incident"),
    ):
        if task.source.startswith(prefix):
            return dim(key, label)
    if task.managed:
        return dim("workflow", "业务流程|Workflow")
    return dim("other", "其他|Other") if task.source else dim("manual", "人工|Manual")


def tasks(ws, q):
    field = {"created": "created_at", "due": "due_on", "completed": "completed_at"}[q.by]
    now = timezone.now()
    book = Book(ws, now, resources=["task"])
    period = Q(**q.window(field, field != "due_on"))
    if q.by == "due":
        period = (period & Q(target_at=None)) | Q(**q.window("target_at", True))
    cancelled = Audit.objects.filter(
        workspace=ws, resource="task", target=OuterRef("pk"), action__in=("supersede", "cancel")
    )
    source = product.tasks(ws, Task.objects.filter(period, workspace=ws)).annotate(
        cancelled=Exists(cancelled)
    )
    for r in (
        source.select_related("shipment", "owner__user", "team")
        .order_by("-" + field, "-pk")
        .iterator(chunk_size=300)
    ):
        start = timezone.localdate(r.created_at)
        end = timezone.localdate(r.completed_at) if r.completed_at else None
        pending = end is None
        due = timezone.localdate(r.target_at) if r.target_at else r.due_on
        late = pending and (r.target_at < now if r.target_at else due < q.today)
        finished = not pending and not r.cancelled
        values = dict(
            pending=pending,
            overdue=late,
            urgent=pending and r.priority == "high",
            unassigned=pending and not r.owner_id,
            inactive=bool(pending and r.owner_id and not r.owner.active),
            managed=r.managed,
            finished=finished,
            cancelled=r.cancelled,
            ontime=(r.completed_at <= r.target_at if r.target_at else end <= due)
            if finished
            else None,
            age=(q.today - start).days if pending else None,
            late_days=(q.today - due).days if late else None,
            elapsed=hours(r.created_at, r.completed_at) if finished else None,
            jobs=(r.shipment_id,) if r.shipment_id else (),
        )
        j = r.shipment
        dims = dict(
            owner=who(book.accountable("task", r.pk, assigned=r.owner_id) if pending else r.owner),
            team=dim(r.team_id, r.team.name if r.team_id else None),
            kind=origin(r),
            priority=dim(r.priority),
            state=dim("overdue", "逾期未完成|Overdue")
            if late
            else dim("pending", "待办|Pending")
            if pending
            else dim("cancelled", "取消或替代|Cancelled or superseded")
            if r.cancelled
            else dim("done", "已完成|Completed"),
        )
        dims.update(lane(j) if j else {k: dim(None) for k in LANE})
        dims.update(
            mode=dim(j.mode if j else None),
            direction=dim(j.direction if j else None),
            customer=dim(j.customer_id, j.customer_name) if j else dim(None),
        )
        notes = [
            extra("创建|Created", start),
            extra(
                "到期|Due",
                timezone.localtime(r.target_at).isoformat(timespec="minutes")
                if r.target_at
                else r.due_on,
            ),
            extra("完成|Completed", end),
        ]
        if j:
            notes.append(extra("单票|Job", j.number, f"/shipments/{j.pk}"))
        yield Fact(
            {"created": start, "completed": end, "due": due}[q.by],
            r.number,
            f"/tasks/{r.pk}",
            dims,
            values,
            notes,
            j.number if j else "",
        )


TASKS = Report(
    "tasks",
    "待办与异常|Tasks & exceptions",
    "以可见任务为单位，含人工和系统任务。在办任务按当前责任人归集。采用更早的团队时限与业务到期日，按当前状态统计。取消、被替代的任务不计入完成率及办理时长。|Open tasks are grouped by the current holder. Status uses the earlier of the team target and due date. Completion metrics exclude cancelled and superseded work.",
    {"due": "到期日|Due date", "created": "创建日|Created", "completed": "完成日|Completed"},
    ("owner", "team", "kind", "state", "priority", "mode", "direction", "customer", *LANE),
    (
        count("tasks", "任务数|Tasks"),
        Measure("pending", "未完成|Open"),
        Measure("overdue", "已逾期|Overdue"),
        Measure("urgent", "未完成紧急项|Urgent open"),
        Measure("unassigned", "待指定经办人|Awaiting assignment"),
        Measure("inactive", "原负责人停用|Inactive owner"),
        Measure("managed", "受流程约束|Managed by workflow"),
        distinct("jobs", "关联单票|Linked jobs"),
        Measure("finished", "已完成|Completed"),
        Measure("cancelled", "已取消或替代|Cancelled or superseded"),
        rate("ontime", "按期完成率|On time", "仅含已完成任务。|Among completed tasks."),
        mean("elapsed", "平均处理用时|Time to completion", "h"),
        mean("age", "待办平均天数|Open age"),
        mean(
            "late_days",
            "平均逾期天数|Days overdue",
            note="仅统计逾期未处理项。|Overdue open tasks only.",
        ),
    ),
    tasks,
    "owner",
    "overdue",
)

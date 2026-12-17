# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One customer request, including any document hand-off, remains a single case."""

from collections import Counter, defaultdict

from django.db.models import Count, F, Q
from django.utils import timezone

from ..access import STAFF
from ..boards.base import route
from ..care import flow
from ..care.attention import WAITING, clock
from ..care.models import ENDED, CaseEvent, ServiceCase
from ..models import Role, Task
from ..ownership.read import Book
from ..portal.models import PaperRequest
from ..portal.submissions import DUTY, SLUG
from .definitions import (
    LANE,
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
from .desk import hours
from .query import chunks

PUBLIC = {
    "ask",
    "message",
    "send",
    "deliver",
    "paper_request",
    "paper_return",
    "paper_accept",
    "paper_void",
}


def evidence(ws, batch):
    # No file contents, prices or correspondence are required to establish timing.
    links = {flow.path(c): c.pk for c in batch}
    ids = [c.pk for c in batch]
    papers = PaperRequest.objects.filter(workspace=ws, case_id__in=ids).values_list("pk", "case_id")
    links.update({route(SLUG, pk): case for pk, case in papers})
    tasks = defaultdict(list)
    for paths in chunks(links):
        rows = (
            Task.objects.filter(
                workspace=ws, managed=True, source__in=(flow.SOURCE, DUTY), work_link__in=paths
            )
            .select_related("owner__user", "team")
            .defer("notes", "customer_draft", "resolution")
            .annotate(
                moves=Count(
                    "allocations",
                    filter=Q(allocations__workspace=ws, allocations__previous__isnull=False)
                    & ~Q(allocations__previous_id=F("allocations__member_id")),
                )
            )
            .order_by("pk")
        )
        for task in rows:
            tasks[links[task.work_link]].append(task)
    history = defaultdict(list)
    rows = (
        CaseEvent.objects.filter(workspace=ws, case_id__in=ids)
        .only("case_id", "kind", "actor_id", "created_at", "state", "previous")
        .order_by("pk")
    )
    for e in rows:
        history[e.case_id].append(e)
    return tasks, history


def original_due(tasks, events):
    initial = next((t for t in tasks if t.source == flow.SOURCE), None)
    # A later duty must never take the place of a missing intake record.
    first_change = next((e for e in events if e.kind != "open" and e.previous != e.state), None)
    if (
        not initial
        or not events
        or events[0].kind != "open"
        or (first_change and first_change.created_at < initial.created_at)
    ):
        return None
    return initial.due_on


def summarize(c, tasks, events, q, now, book):
    opened = timezone.localdate(c.created_at)
    closed = timezone.localdate(c.resolved_at) if c.resolved_at else None
    due = original_due(tasks, events)
    active = c.state not in ENDED
    done = c.state == "done"
    waiting = c.state in WAITING
    current = next((t for t in reversed(tasks) if t.completed_at is None), None) if active else None
    if active:
        owner = (
            book.accountable("task", current.pk, assigned=current.owner_id)
            if current
            else book.accountable("servicecase", c.pk)
        )
    else:
        owner = c.delivered_by if done else None
    team = current.team if current else None
    _, target, past = clock(c.due_on, current, q.today, now)
    late = active and past
    first = (
        next((e.created_at for e in events if e.actor_id and e.kind in PUBLIC), None)
        if c.portal_id
        else None
    )
    totals = Counter(e.kind for e in events)
    j = c.shipment
    dims = dict(
        state=dim(c.state, flow.STATES[c.state]),
        kind=dim(c.kind, flow.KIND[c.kind]),
        channel=dim(c.channel, flow.CHANNEL[c.channel]),
        customer=dim(c.customer_id, c.customer.name),
        job=dim(j.pk, j.number) if j else dim(None),
        owner=who(owner),
        team=dim(team.pk, team.name) if team else dim(None),
        mode=dim(j.mode if j else None),
        direction=dim(j.direction if j else None),
        category=dim(j.category if j else None),
    )
    dims.update(lane(j) if j else {k: dim(None) for k in LANE})
    values = dict(
        jobs=(j.pk,) if j else (),
        active=active,
        overdue=late,
        unassigned=active and (not current or not current.owner_id),
        customer_wait=waiting,
        office_wait=active and not waiting,
        originals=c.state == "file",
        check=c.state in ("receipt", "filing"),
        unreturned=bool(c.portal_id and active and not first),
        response=hours(c.created_at, first),
        completed=done,
        declined=c.state == "declined",
        withdrawn=c.state == "void",
        punctual=(closed <= due) if done and due else None,
        unknown=done and not due,
        resolution=hours(c.created_at, c.resolved_at) if done else None,
        corrective=totals["paper_return"],
        rework=totals["dispute"],
        duties=len(tasks),
        handovers=sum(t.moves for t in tasks),
    )
    notes = [
        extra("登记日|Opened", opened),
        extra("原跟进日|Original due", due),
        extra("工单跟进日|Case due", c.due_on),
        extra("结论日|Resolved", closed),
    ]
    if first:
        notes.append(
            extra(
                "门户首次回应|First portal response",
                timezone.localtime(first).isoformat(timespec="minutes"),
            )
        )
    if current:
        notes.extend(
            [
                extra("当前任务|Open task", current.number, f"/tasks/{current.pk}"),
                extra("任务到期日|Task due", current.due_on),
            ]
        )
        if target:
            notes.append(
                extra(
                    "团队期限|Team deadline",
                    timezone.localtime(target).isoformat(timespec="minutes"),
                )
            )
    if j:
        notes.append(extra("关联单票|Job", j.number, f"/shipments/{j.pk}"))
    return Fact(
        {"created": opened, "due": c.due_on, "resolved": closed}[q.by],
        c.number,
        flow.path(c),
        dims,
        values,
        notes,
        j.number if j else "",
        source=dict(task=current.number if current else ""),
    )


def rows(ws, q):
    field = {"created": "created_at", "due": "due_on", "resolved": "resolved_at"}[q.by]
    cases = (
        ServiceCase.objects.filter(workspace=ws, **q.window(field, q.by != "due"))
        .select_related("customer", "shipment", "delivered_by__user")
        .defer("request", "subject", "contact", "reference", "reference_key")
        .order_by("-" + field, "-pk")
    )
    now = timezone.now()
    book = Book(ws, now, resources=["task", "servicecase"])
    for batch in chunks(cases.iterator(chunk_size=300)):
        tasks, history = evidence(ws, batch)
        for c in batch:
            yield summarize(c, tasks[c.pk], history[c.pk], q, now, book)


CASES = Report(
    "cases",
    "客户服务工单|Customer service cases",
    "每张工单一次。状态按查询时点，逾期取工单、当前任务与团队目标中最早期限。在办时按当前责任人归集，待接手仍由分派人负责，已办结取实际交付人。|One row per case at query time. Overdue uses the earliest case, task or team deadline. Owner is the open duty holder or, on completion, the worker who delivered.",
    {
        "created": "登记日|Opened",
        "due": "工单跟进日|Current case due",
        "resolved": "结论日|Resolution date",
    },
    (
        "state",
        "kind",
        "channel",
        "job",
        "owner",
        "team",
        "customer",
        "mode",
        "direction",
        "category",
        *LANE,
    ),
    (
        count("total", "服务工单数|Cases"),
        Measure("active", "未结工单|Open cases"),
        Measure("overdue", "逾期未结|Overdue open"),
        Measure("unassigned", "待指定经办人工单|Awaiting assignment"),
        Measure("customer_wait", "等客户处理|Waiting for customer"),
        Measure("office_wait", "待内部处理|With forwarder"),
        Measure("originals", "等客户交件|Awaiting original or correction"),
        Measure("check", "待核收或确认单证|File checks pending"),
        Measure("unreturned", "门户未首复|Open without portal reply"),
        mean(
            "response",
            "平均首次回应用时|Average first reply",
            "h",
            "仅门户申请，计算至首次对客消息、补件要求、报价发布或结果交付，内部备注不计。|Portal cases only, until the first published reply, file request, offer or result. Internal notes are excluded.",
        ),
        Measure("completed", "已办结|Completed"),
        Measure("declined", "客户拒绝|Declined"),
        Measure("withdrawn", "已撤回|Withdrawn"),
        rate(
            "punctual",
            "原期办结率|Completed by original due date",
            "仅含首条工单任务期限可核的已办结工单。|Completed cases with a verifiable original task due date only.",
        ),
        Measure("unknown", "办结缺原期限|Completed without original due"),
        mean(
            "resolution",
            "平均办结用时|Time to completion",
            "h",
            "含等待客户时间，仅计已办结。|Includes customer wait. Completed cases only.",
        ),
        Measure("corrective", "文件退补次数|Files returned for correction"),
        Measure("rework", "交付返工次数|Rework requests"),
        Measure("duties", "历次任务|Tasks across stages"),
        Measure(
            "handovers",
            "任务改派次数|Team reassignments",
            note="仅计团队内原负责人更换，不含首次分派或业务阶段切换。|Team allocations that change an existing owner, excluding initial assignments and stage changes.",
        ),
        distinct("jobs", "关联单票|Linked jobs"),
    ),
    rows,
    "owner",
    "overdue",
    roles=(*STAFF, Role.AUDITOR),
)

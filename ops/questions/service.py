# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read-only answers about customer requests and original-file handovers."""

import hashlib
import json
import re

from django.core.serializers.json import DjangoJSONEncoder
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import COMMERCIAL, positive_id, require
from ..boards.base import route
from ..care import flow
from ..care.attention import customer_work, reviewed
from ..care.boards import ServiceCases
from ..care.models import ServiceCase
from ..models import Shipment
from ..ownership.read import Book
from ..portal.desk import CustomerFiles
from ..portal.models import PaperRequest
from ..portal.submissions import KINDS, SLUG, STATES
from . import service_costs
from .journey import instant, joined
from .references import SERVICE_CODE

INTENT = re.compile(
    r"工单|客户(?:请求|服务|待办|还?在等|交件|原件|还?缺|文件)|等(?:待)?(?:谁|客户)|补件|补交|交件|核收|"
    r"(?:缺|待补|还没收|未收).{0,7}(?:原件|文件|资料)|"
    r"\b(?:service (?:cases?|tickets?|requests?)|customer (?:cases?|documents?|files?|requests?|tickets?)|"
    r"file (?:handoffs?|requests?)|document (?:requests?|submissions?)|waiting (?:on|for) (?:the )?(?:client|customer|whom?)|"
    r"missing (?:originals?|documents?|files?)|who (?:are we|is the customer) waiting (?:for|on))\b",
    re.I,
)
REPEAT = re.compile(
    r"(?:现在呢|更新了吗|有变化吗|谁(?:在)?(?:负责|跟进|处理|办)|下一步(?:呢|做什么|怎么做)?|再查一次|重查|刷新|进展如何|"
    r"客户回了吗|还有哪些|哪些(?:原件|文件)|逾期了吗|(?:check|look) again|refresh|what (?:changed|now|next)|"
    r"who (?:is handling this|is responsible|is next|owns this)|any updates?|is it overdue)[ ?!。！？]*",
    re.I,
)
WHOLE_JOB = re.compile(
    r"(?:这票|本票)(?:的)?(?:所有|全部)(?:客户|服务)?(?:工单|补件|交件|请求)|"
    r"all (?:open )?(?:cases|requests|files) (?:on|for) this (?:job|shipment)",
    re.I,
)
RANGE = re.compile(
    r"所有工单|本月|上月|上个?季度|上周|今年|去年|近[0-9]+天|按(?:部门|处理人|负责人|日期|客户|月份|分支)|"
    r"\b(?:this|last|next) (?:week|month|quarter|year)|\bby (?:department|owner|day|customer|office)\b",
    re.I,
)
MAX_ROWS = 8


def invalid(q):
    return ValidationError(
        q.t(
            "请按一个单票、工单或交接号核对当前进度。分组和期间请在客户服务报表中查询。",
            "Check one job, service request or file reference. Use the service report for groups or periods.",
        )
    )


def requested(q, codes):
    if SERVICE_CODE.search(q.text) or not codes and service_costs.follow(q):
        return True
    prior = q.prior.get("customer_work")
    if prior and REPEAT.fullmatch(q.text):
        return True
    if not (INTENT.search(q.text) or WHOLE_JOB.search(q.text)):
        return False
    return bool(codes or q.req.data.get("shipment") or q.prior.get("job") or prior)


def file_status(q, r, d):
    t = q.t
    kind = t(*KINDS[r.kind].split("|"))
    state = t(*STATES[r.state].split("|"))
    detail = ""
    if d:
        detail = (
            t("已归档，需另补", "Archived, request a replacement")
            if d.archived_reason
            else (t("已复核", "Reviewed") if d.reviewed_by_id else t("待复核", "Pending review"))
        )
    status = joined(kind, "V" + str(r.revision) if r.revision else "", state, detail)
    return status, dict(
        label=r.number,
        value=status,
        to=route(SLUG, r.pk),
        note=joined(t("交件期限", "File due"), r.due),
    )


def status(q, item):
    t = q.t
    c, r = item.case, item.paper
    parts = []
    if c:
        parts.extend([t(*flow.KIND[c.kind].split("|")), t(*flow.STATES[c.state].split("|"))])
    if r:
        parts.append(file_status(q, r, item.document)[0])
    return joined(*parts)


def duty(q, item, holder):
    t = q.t
    task = item.task
    if not item.active:
        return t("此项已结束", "No open duty")
    values = [t("待客户", "Waiting for customer") if item.customer else t("待我方", "Our turn")]
    capacity = holder["capacity"]
    values.extend(
        [
            t("分派负责人", "Dispatcher")
            if capacity == "dispatch"
            else t("复核人", "Reviewer")
            if capacity == "review"
            else t("经办人", "Handler"),
            holder["name"],
        ]
    )
    if holder["dispatch_by"]:
        values.extend([t("分派期限", "Assign by"), instant(holder["dispatch_by"])])
    if task:
        if task.team_id and task.team.workspace_id == q.ws.pk:
            values.append(task.team.name)
    else:
        values.append(t("请核对缺失的当前任务", "Check missing active task"))
    values.extend([t("跟进日", "Follow up by"), item.due])
    if item.target:
        values.extend([t("团队期限", "Team target"), instant(item.target)])
    if item.late:
        values.append(t("已逾期", "Overdue"))
    return joined(*values)


def record(q, item, holder):
    o = item.record
    return dict(
        label=o.number,
        value=status(q, item),
        note=duty(q, item, holder),
        to=flow.path(o) if item.case else route(SLUG, o.pk),
        ask=o.number,
    )


def details(q, item, can_read, selected, holder):
    t = q.t
    rows = []
    if item.case:
        rows.append(
            dict(
                label=item.case.number,
                value=t(*flow.STATES[item.case.state].split("|")),
                to=flow.path(item.case),
                note=joined(t("工单跟进日", "Case due"), item.case.due_on),
            )
        )

    def file_rows(p, d):
        rows.append(file_status(q, p, d)[1])
        if d:
            rows.append(
                dict(
                    label=t("关联单证", "Related document"),
                    value=f"{d.number} V{d.version}",
                    to=f"/documents/{d.pk}",
                )
            )

    if item.paper:
        file_rows(item.paper, item.document)
    if selected and selected != item.paper:
        file_rows(selected, reviewed(q.ws, [selected]).get(selected.pk))
    task = item.task
    if task and (can_read or task.source == flow.SOURCE):
        rows.append(dict(label=task.number, value=duty(q, item, holder), to=f"/tasks/{task.pk}"))
    return rows


def select(q, codes):
    ws, req = q.ws, q.req
    prior = q.prior.get("customer_work") or {}
    ids = set(SERVICE_CODE.findall(q.text.upper()))
    if len(ids) > 1 or RANGE.search(WHOLE_JOB.sub(" ", q.text)):
        raise invalid(q)
    number = next(iter(ids), "")
    key = None
    if codes:
        key = get_object_or_404(Shipment, workspace=ws, number=next(iter(codes))).pk
    elif req.data.get("shipment"):
        key = positive_id(req.data["shipment"])
    if not number and not codes and not WHOLE_JOB.search(q.text):
        number = prior.get("number", "")
    case = paper = job = None
    if number:
        if number.startswith("CP"):
            require(req, CustomerFiles.read)
            paper = get_object_or_404(
                PaperRequest.objects.select_related("shipment", "case").defer(
                    "message",
                    "closure",
                    "case__contact",
                    "case__subject",
                    "case__request",
                    "case__reference",
                    "case__reference_key",
                ),
                workspace=ws,
                number=number,
                shipment__workspace=ws,
                access__workspace=ws,
            )
            case = paper.case
            if case and (
                case.workspace_id != ws.pk
                or case.shipment_id != paper.shipment_id
                or case.portal_id != paper.access_id
            ):
                raise invalid(q)
            job = paper.shipment
        else:
            case = get_object_or_404(
                ServiceCase.objects.select_related("shipment").defer(
                    "contact", "subject", "request", "reference", "reference_key"
                ),
                workspace=ws,
                number=number,
            )
            job = case.shipment
        if (job and job.workspace_id != ws.pk) or (key and (not job or key != job.pk)):
            raise invalid(q)
    else:
        key = key or q.prior.get("job")
        if not key:
            raise invalid(q)
        job = get_object_or_404(Shipment, workspace=ws, pk=key)
    return job, case, paper, number


def answer(q, codes):
    require(q.req, ServiceCases.read)
    job, case, paper, number = select(q, codes)
    if case and not paper and (service_costs.AMOUNTS.search(q.text) or service_costs.follow(q)):
        return service_costs.answer(q, case)
    can_read = q.req.member.role in CustomerFiles.read
    t = q.t
    items = customer_work(
        q.ws, job=job, case=case, selected=paper, files=can_read, now=timezone.now()
    )
    active = sum(i.active for i in items)
    waiting = sum(i.customer for i in items if i.active)
    late = sum(i.late for i in items)
    counts = dict(active=active, customer=waiting, office=active - waiting, late=late)
    key = job.pk if job else None
    book = Book(q.ws, timezone.now(), resources=["task", "servicecase", "paperrequest"])
    holders = [book.for_work(i.task, i.record) if i.active else None for i in items]
    signature = [
        (i.basis(), (h["id"], h["member"], h["capacity"], h["dispatch_by"]) if h else None)
        for i, h in zip(items, holders, strict=True)
    ]
    if paper:
        signature.append((paper.pk, paper.version))
    digest = hashlib.sha256(json.dumps(signature, cls=DjangoJSONEncoder).encode()).hexdigest()
    prior = q.prior.get("customer_work") or {}
    changed = bool(
        prior
        and prior["number"] == number
        and q.prior.get("job") == key
        and prior["digest"] != digest
    )
    scope = dict(job=key, customer_work=dict(number=number, digest=digest))
    notes = []
    options = [t("再查一次", "Check again")]
    if changed:
        notes.append(
            t("跟进依据已变化，以下为当前记录。", "Evidence changed. Showing current records.")
        )
    if number:
        item = items[0]
        holder = holders[0]
        to = route(SLUG, paper.pk) if paper else flow.path(case)
        line = joined(item.record.number, status(q, item), duty(q, item, holder))
        rows = details(q, item, can_read, paper, holder)
        if case and not paper and case.kind == "extra" and q.req.member.role in COMMERCIAL:
            options.append(t("工单全部收付", "All service charges"))
        if paper and paper != item.paper:
            notes.append(
                t(
                    "查询的交接已由后续补件接替，当前工作以工单最新交接为准。",
                    "A later request replaced this handoff. Current work follows the latest file.",
                )
            )
        if job:
            rows.append(
                dict(label=t("关联单票", "Shipment"), value=job.number, to=f"/shipments/{key}")
            )
            options.append(t("这票所有工单和补件", "All open cases on this shipment"))
    else:
        to = f"/shipments/{key}"
        line = t(
            f"{job.number} 有 {active} 项待跟进，待客户 {waiting} 项，待我方 {active - waiting} 项，逾期 {late} 项。",
            f"{job.number} has {active} open. Waiting for the customer {waiting}, with us {active - waiting}, overdue {late}.",
        )
        rows = [record(q, i, h) for i, h in zip(items[:MAX_ROWS], holders[:MAX_ROWS], strict=True)]
        if rows:
            line += (
                "\n"
                + t("优先核对 ", "Check first ")
                + joined(rows[0]["label"], rows[0]["value"], rows[0]["note"])
            )
        notes.append(
            t(
                "只列未完客户工单和可见的独立交件。同一工单的补件合并显示。",
                "Open service cases and visible standalone files. A requested file counts with its case.",
            )
        )
        if active > MAX_ROWS:
            notes.append(
                t(
                    f"按紧急程度显示前 {MAX_ROWS} 项。其余可在单票中查看。",
                    f"Showing the first {MAX_ROWS} by urgency. Open the shipment to see the rest.",
                )
            )
    if job:
        options.append(t("运输进度", "Shipment status"))
    if not can_read:
        notes.append(
            t(
                "当前岗位仅能核对工单。未展示独立交件和文件明细。",
                "Case access only. Standalone submissions and file details are excluded.",
            )
        )
    notes.append(t("仅核对记录，未办理或发送。", "Read only. No action taken or message sent."))
    return q.result(
        line,
        joined(t("客户工单与补件", "Service and files"), number or job.number),
        to=to,
        scope=scope,
        notes=notes,
        rows=rows,
        options=options,
        changed=changed,
        shipment=key,
        service=counts,
        attention=next_check(q, items[0]) if items else None,
    )


def next_check(q, item):
    """The first link opens the current source. Only that source can offer a permitted write."""
    c, r, d = item.case, item.paper, item.document
    t = q.t
    if r and r.state in ("requested", "change", "received"):
        label = {
            "requested": ("查看客户交件要求", "Check requested file"),
            "change": ("核对补正要求", "Check correction request"),
            "received": ("核对本次交件", "Check current submission"),
        }[r.state]
        return dict(label=t(*label), to=route(SLUG, r.pk))
    if d and not d.reviewed_by_id and not d.archived_reason and (not c or c.state == "filing"):
        return dict(label=t("复核关联单证", "Check related document"), to=f"/documents/{d.pk}")
    if not c or not item.active:
        return None
    if c.state == "filing" and d:
        label = (
            ("核对归档与重补", "Check archived document")
            if d.archived_reason
            else ("核对补件结果", "Verify document outcome")
        )
    else:
        label = {
            "new": ("核对受理条件", "Check intake"),
            "waiting": ("核对客户补充要求", "Check outstanding questions"),
            "pricing": ("核对追加服务范围", "Check service scope"),
            "review": ("核对独立复核要求", "Check review requirements"),
            "ready": ("查看待交付报价", "Check proposed offer"),
            "sent": ("跟进客户决定", "Check customer decision"),
            "accepted": ("核对派工", "Check assignment"),
            "working": ("核对服务交付", "Check service delivery"),
            "delivered": ("核对客户验收", "Check customer acknowledgement"),
            "disputed": ("核对异议和返工", "Check disputed work"),
            "confirming": ("核对验收凭据", "Check acceptance evidence"),
        }.get(c.state, ("查看工单进度", "Check service progress"))
    return dict(label=t(*label), to=flow.path(c))

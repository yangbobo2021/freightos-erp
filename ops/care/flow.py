# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Trace work through acknowledgement. A work request alone does not create a receivable."""

from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from ..access import DESK, LEADS, revise
from ..billing.identity import key
from ..boards.base import route
from ..boards.duties import live, request_action, resolve_action
from ..boards.freight import ensure
from ..models import Role, Stage
from ..records import ensure_open
from .models import ENDED, CaseEvent, ServiceCase

SLUG = "service-cases"
DESK_ROLES = (*LEADS, Role.OPS, Role.SERVICE, Role.SALES)
EXECUTORS = (*DESK, Role.DISPATCH, Role.WAREHOUSE, Role.CUSTOMS)
KIND = {
    "information": "资料补充|Missing information",
    "extra": "追加服务|Additional service",
    "change": "委托变更|Change request",
    "issue": "异常与投诉|Exception or complaint",
    "question": "业务查询|Service enquiry",
}
CHANNEL = {
    "mail": "邮件|Email",
    "phone": "电话|Phone",
    "meeting": "面谈|In person",
    "message": "消息|Message",
    "agent": "代理交接|Agent",
    "portal": "客户自助|Customer portal",
}
STATES = {
    "new": "待受理|New",
    "waiting": "待客户补件|Awaiting information",
    "file": "待客户交件|Awaiting document",
    "receipt": "待核收原件|Check submission",
    "filing": "待确认单证|Check reviewed document",
    "pricing": "待核价|Pricing",
    "review": "待独立复核|In review",
    "ready": "待交付报价|Ready to send",
    "sent": "待客户决定|Awaiting decision",
    "accepted": "待派工|Accepted",
    "working": "办理中|In progress",
    "delivered": "待验收|Awaiting acknowledgement",
    "disputed": "待返工|Rework requested",
    "confirming": "客户已验收|Receipt to verify",
    "done": "已完成|Completed",
    "declined": "客户拒绝|Declined",
    "void": "已撤回|Withdrawn",
}
EVENTS = {
    "open": "登记需求|Received",
    "bind": "关联单票|Linked shipment",
    "ask": "要求补件|Information requested",
    "reply": "客户补件|Information received",
    "paper_request": "指定补件|File requested",
    "paper_submit": "提交原件|File submitted",
    "paper_return": "退回补正|Correction requested",
    "paper_accept": "转入单证复核|Sent to document review",
    "paper_void": "终止交接|File request closed",
    "file_check": "核对已复核单证|File checked",
    "file_archived": "原件归档待另补|Archived, new evidence needed",
    "note": "接洽记录|Contact",
    "pricing": "请求核价|Pricing requested",
    "price": "提交报价|Priced",
    "review": "复核报价|Price review",
    "send": "发出确认稿|Offer delivered",
    "answer": "客户选择|Customer decision",
    "amend": "变更报价|Revision",
    "start": "派工|Assigned",
    "deliver": "记录交付|Delivered",
    "dispute": "客户异议|Dispute",
    "client_accept": "客户验收|Customer receipt",
    "message": "门户往来|Client correspondence",
    "finish": "确认结果|Acknowledged",
    "void": "撤回|Withdrawn",
}
SOURCE = "case-work"
WORK_FROZEN = (
    "review",
    "ready",
    "sent",
    "accepted",
    "working",
    "delivered",
    "disputed",
    "confirming",
)


def path(c):
    return route(SLUG, c.pk)


def event(
    board, c, action, proof, *, previous=None, commercial=False, doc=None, message="", **facts
):
    if doc:
        facts.update(number=doc.number, version=doc.version, checksum=doc.checksum)
    return board.add(
        CaseEvent,
        case=c,
        actor=getattr(board.req, "member", None),
        portal=getattr(board.req, "portal", None),
        message=message,
        kind=action,
        evidence=proof,
        commercial=commercial,
        previous=c.state if previous is None else previous,
        state=c.state,
        attachment=doc,
        facts=facts,
    )


def move(
    board, c, state, action, proof, *, commercial=False, doc=None, owner=None, attrs=None, **facts
):
    previous = c.state
    resolve_action(board.req, path(c), SOURCE, EVENTS[action].split("|")[0] + " · " + c.number)
    revise(c, state=state, resolved_at=timezone.now() if state in ENDED else None, **(attrs or {}))
    event(board, c, action, proof, previous=previous, commercial=commercial, doc=doc, **facts)
    if state not in (*ENDED, "file", "receipt"):
        task(board, c, owner)


def task(board, c, owner=None):
    return request_action(
        board.req,
        path(c),
        SOURCE,
        STATES[c.state].split("|")[0] + " · " + c.number,
        owner=owner,
        shipment=c.shipment,
        due=c.due_on,
        urgent=c.state == "disputed" or c.due_on < timezone.localdate(),
    )


def start(board, d, *, portal=False):
    shipment = d.get("shipment")
    customer = d.get("customer")
    ensure(customer or shipment, "请选择客户或单票。")
    if shipment:
        ensure_open(shipment)
        ensure(not customer or shipment.customer_id == customer.pk, "客户与单票不符。")
        customer = shipment.customer
    ensure(customer.active, "客户已停用。")
    ensure(d["channel"] != "portal" or portal, "客户自助来源仅接受已授权的客户请求。")
    name = key(d["reference"])
    ensure(len(name) <= 180 and any(x.isalnum() for x in name), "请核实客户请求编号。")
    ensure(d["due_on"] >= timezone.localdate(), "请指定今天或以后的处理日期。")
    d = dict(
        d,
        customer=customer,
        reference_key=name,
        created_by=getattr(board.req, "member", None),
        portal=board.req.portal if portal else None,
    )
    c = board.add(ServiceCase, "SR", **d)
    event(board, c, "open", d["reference"], previous="")
    task(board, c)
    return c


def bind(board, c, d):
    job = d["shipment"]
    ensure(job.customer_id == c.customer_id, "单票客户与工单不符。")
    if c.portal_id:
        from ..portal.services import permitted_contact

        permitted_contact(board.req, c, job)
    move(board, c, c.state, "bind", d["evidence"], attrs={"shipment": job}, shipment=job.number)


def assign(board, c, d):
    job = c.shipment
    if job:
        ensure_open(job)
    if c.kind == "extra":
        ensure(c.state in ("accepted", "disputed"), "请先核对报价和客户决定。")
    rep = d["operator"]
    ensure(d["due_on"] >= timezone.localdate(), "交付期限已过。")
    move(
        board,
        c,
        "working",
        "start",
        d["evidence"],
        owner=rep,
        attrs={"operator": rep, "due_on": d["due_on"]},
        operator=rep.user.get_username(),
        due_on=str(d["due_on"]),
    )


def delivery(board, c, d):
    active = live(board.req, path(c), SOURCE).first()
    rep = active.owner_id if active else c.operator_id
    if board.req.member.pk != rep and board.req.member.role not in LEADS:
        raise PermissionDenied("请由本次承办人或主管登记交付。")
    if c.shipment_id:
        ensure_open(c.shipment)
    when = d["at"]
    ensure(
        c.created_at.replace(second=0, microsecond=0) <= when <= timezone.now(),
        "交付时间需在受理后且不能晚于当前时间。",
    )
    if c.kind == "extra":
        plan = c.plans.get(revision=c.revision)
        ensure(
            plan.approved_at and when >= plan.approved_at.replace(second=0, microsecond=0),
            "交付不得早于客户确认。",
        )
    move(
        board,
        c,
        "delivered",
        "deliver",
        d["evidence"],
        doc=d["document"],
        attrs={"delivered_by": board.req.member, "delivered_at": when},
        at=when.isoformat(),
        message=d.get("message", ""),
    )


def acknowledge(board, c, d):
    if c.shipment_id:
        ensure_open(c.shipment)
    if d["decision"] == "dispute":
        move(board, c, "disputed", "dispute", d["evidence"])
        return
    if c.kind == "extra":
        from .offers import recognize

        ensure(c.delivered_by_id != board.req.member.pk, "请由承办以外的同事核对客户验收凭据。")
        recognize(board, c)
    move(board, c, "done", "finish", d["evidence"])


def guard_step(job, target):
    if target not in (Stage.CLOSED, Stage.CANCELLED):
        return
    ensure(
        not job.service_cases.exclude(state__in=ENDED).exists(),
        "单票尚有待处理的服务工单，请先确认结果或撤回。",
    )
    if target == Stage.CANCELLED:
        ensure(
            not job.service_cases.filter(state="done", kind="extra").exists(),
            "已有完成的追加作业，请保留该单票和服务依据。",
        )


def guard_edit(job, attrs):
    changed = set()
    for field in (
        "customer",
        "mode",
        "direction",
        "origin",
        "destination",
        "category",
        "equipment",
        "quantity",
    ):
        if field in attrs and getattr(job, field) != attrs[field]:
            changed.add(field)
    if not changed:
        return
    if "customer" in changed:
        ensure(not job.service_cases.exists(), "单票已关联服务记录，不能更改客户。")
    ensure(
        not job.service_cases.filter(kind="extra", state__in=(*WORK_FROZEN, "done")).exists(),
        "已有服务报价或已受理追加作业，请保留当时的运输条件。",
    )

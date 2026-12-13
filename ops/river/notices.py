# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Container handling requires separate nomination, status and visit responses."""

from datetime import timedelta

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from . import common as c
from . import quays
from .models import RiverNotice, RiverNoticeEvent

BOARD = "river-notices"
SIDES = {"collect": "提箱上船|Collect", "deliver": "卸船送箱|Deliver"}
STATUSES = {
    "ready": "可操作|Available",
    "blocked": "暂停|Blocked",
    "missing": "未就绪|Unavailable",
    "check": "需复核|Review",
}
ISSUERS = {"customer": "委托人|Principal", "owner": "箱东|Box owner"}
STATES = {
    "open": "待预报|Pending",
    "sent": "待受理|Awaiting reply",
    "accepted": "已受理|Accepted",
    "declined": "已拒绝|Declined",
    "recall": "撤回中|Withdrawing",
    "cancelled": "已撤回|Withdrawn",
    "used": "已作业|Handled",
    "void": "已释放|Released",
}
EVENTS = {
    "nominate": "提送指定|Nomination",
    "revoke": "撤回指定|Revoke nomination",
    "query": "查询状态|Status query",
    "status": "状态回执|Status response",
    "send": "登记已预报|Record pre-notification",
    "accept": "受理回执|Acceptance",
    "decline": "拒绝回执|Decline",
    "recall": "登记撤回申请|Record withdrawal",
    "cancel": "撤回确认|Withdrawal confirmed",
    "refuse": "不予撤回|Withdrawal declined",
    "use": "凭据已用|Handled",
}
OPEN = ("open", "declined", "cancelled")
RETIRED = ("used", "void")
RELATIONS = (
    "issuer",
    "nominee",
    "call__terminal__operator",
    "call__window__terminal__operator",
    "call__run__formation__operator",
    "load__lot__order__customer",
    "load__lot__owner",
    "load__lot__order__operator",
    "load__vessel",
)


def build(hop):
    records = []
    for x in hop.loads.select_related("lot"):
        if not x.lot.code:
            continue
        for side, call in (("collect", hop.first), ("deliver", hop.last)):
            records.append(
                RiverNotice(
                    workspace_id=x.workspace_id,
                    load=x,
                    call=call,
                    side=side,
                    number=f"I{side[0].upper()}{x.pk}",
                )
            )
    RiverNotice.objects.bulk_create(records)


def release(board, loads):
    notices = RiverNotice.objects.filter(load__in=loads)
    ensure(
        not notices.exclude(state__in=(*OPEN, "void")).exists(), "仍有有效预报，请先取得撤销回执。"
    )
    for x in notices.exclude(state="void"):
        revise(x, state="void")
        resolve_action(board.req, route(BOARD, x.pk), "river-status", "配载解除")
        record_event(board.req, x, "release", load=x.load_id)


def allowed(n, kind):
    if n.state in RETIRED:
        return False
    if kind == "nominate":
        return n.state in OPEN
    if kind == "revoke":
        return bool(n.nominee_id)
    if kind == "status":
        return bool(n.query)
    if kind == "query":
        return True
    if kind == "send":
        return n.state in OPEN
    if kind in ("accept", "decline"):
        return n.state == "sent"
    if kind == "recall":
        return n.state in ("sent", "accepted")
    if kind in ("cancel", "refuse"):
        return n.state == "recall"
    return kind == "use" and n.state == "accepted"


def problem(n, at, require_receipt=False):
    if not n.nominee_id:
        return "缺少指定|No nomination"
    if not n.issuer.active or not n.nominee.active:
        return "指定关联方停用|Nomination party inactive"
    if not n.authorised <= at <= n.until:
        return "指定期限不符|Nomination out of term"
    if n.query:
        return "查询未返回|Pending query"
    if n.status != "ready":
        return STATUSES[n.status] if n.status else "缺少状态|No status"
    if not n.snapshot <= at < n.fresh:
        return "状态过期|Status stale"
    if require_receipt:
        if n.state != "accepted":
            return "尚未受理|Not accepted"
        if not n.valid_from <= at < n.valid_to:
            return "超出受理时段|Outside accepted window"
    return ""


def verify(n, at, actual=False):
    why = problem(n, at, actual)
    ensure(not why, n.load.lot.code + " · " + why.split("|")[0])
    ensure(
        n.nominee_id == n.load.lot.order.operator_id == n.call.run.formation.operator_id,
        "指定承运方已变。",
    )
    ensure(
        n.call.run.state in ("booked", "moving")
        and n.call.state in ("accepted", "arrived")
        and n.call.held,
        "预约未生效或已结束。",
    )
    quays.available(n.call.window)
    ensure(not n.load.vessel.held, "承运船舶已暂停。")


def correlation(n, kind):
    if kind == "revoke":
        return n.nomination
    if kind == "status":
        return n.query
    if kind in ("accept", "decline", "recall"):
        return n.request
    if kind in ("cancel", "refuse"):
        return n.cancellation
    return ""


def transition(n, kind, d):
    ensure(allowed(n, kind) and n.load.active, "当前状态不能记录此项。")
    at = d["at"]
    c.actual(at, n.last_at or n.load.lot.order.confirmed)
    ensure(n.load.lot.code == d["box"] and n.call.visit == d["visit"], "实箱或码头访问号不符。")
    ensure(d.get("correlates", "") == correlation(n, kind), "原始请求或关联凭据编号不符。")
    origin = n.load.lot.order
    if kind == "nominate":
        nominee = origin.operator
        issuer = origin.customer if d["issuer"] == "customer" else n.load.lot.owner
        ensure(
            nominee.number == d["carrier"]
            and nominee.active
            and issuer.active
            and nominee.pk == n.call.run.formation.operator_id,
            "指定承运人或授权主体不符。",
        )
        ensure(d["until"] > at, "指定已过期。")
        n.issuer, n.nominee, n.nomination, n.authorised, n.until = (
            issuer,
            nominee,
            d["reference"],
            at,
            d["until"],
        )
        n.query, n.status, n.snapshot, n.fresh = "", "", None, None
    elif kind == "revoke":
        n.issuer, n.nominee, n.nomination, n.authorised, n.until = None, None, "", None, None
        n.query, n.status, n.snapshot, n.fresh = "", "", None, None
    elif kind == "query":
        n.query = d["reference"]
    elif kind == "status":
        n.status, n.snapshot, n.query = d["status"], at, ""
        n.fresh = at + timedelta(minutes=n.call.terminal.refresh)
        if d.get("until"):
            ensure(d["until"] > at, "状态有效期应晚于快照时间。")
            n.fresh = min(n.fresh, d["until"])
    elif kind == "send":
        verify(n, at)
        n.revision += 1
        n.request, n.response, n.valid_from, n.valid_to = d["reference"], "", None, None
        n.state = "sent"
    elif kind in ("accept", "decline"):
        if kind == "accept":
            start, end = d["valid_from"], d["until"]
            ensure(
                start < end and end > at and max(start, n.call.start) < min(end, n.call.end),
                "受理时段未覆盖该挂靠或已过期。",
            )
            n.valid_from, n.valid_to = start, end
            n.state = "accepted"
        else:
            n.state = "declined"
        n.response = d["reference"]
    elif kind == "recall":
        n.cancellation = d["reference"]
        n.state = "recall"
    elif kind in ("cancel", "refuse"):
        if kind == "cancel":
            n.state = "cancelled"
        else:
            n.state = "accepted" if n.response else "sent"
        n.cancellation = ""
    elif kind == "use":
        verify(n, at, True)
        n.state = "used"
    n.last_at = at


def follow(board, n):
    path = route(BOARD, n.pk)
    risk = (
        n.state == "declined"
        or n.status
        and n.status != "ready"
        or not n.nominee_id
        and n.state not in OPEN
    )
    if n.state not in RETIRED and risk:
        request_action(
            board.req,
            path,
            "river-status",
            n.load.lot.code + " · 核对提送授权、状态和预报回执",
            shipment=n.load.lot.order.shipment,
        )
    elif n.state in RETIRED or not n.query:
        resolve_action(board.req, path, "river-status", "已复核箱务状态")


def apply(board, n, kind, d, *, batch="", row=None):
    transition(n, kind, d)
    revise(n)
    details = {
        k: (v.isoformat() if hasattr(v, "isoformat") else v)
        for k, v in d.items()
        if k not in ("at", "reference", "evidence")
    }
    board.add(
        RiverNoticeEvent,
        notice=n,
        actor=board.req.member,
        kind=kind,
        revision=n.revision,
        at=d["at"],
        reference=d["reference"],
        evidence=d["evidence"],
        details=details,
        batch=batch,
        row=row,
    )
    follow(board, n)
    if batch or kind == "use":
        record_event(board.req, n, kind, reference=d["reference"], batch=batch, row=row)


def handle(board, load, side, data):
    if not load.lot.code:
        return
    n = load.notices.select_related(*RELATIONS).get(side=side)
    apply(
        board,
        n,
        "use",
        dict(
            at=data["at"],
            reference=data["reference"],
            evidence=data["evidence"],
            box=load.lot.code,
            visit=n.call.visit,
        ),
    )

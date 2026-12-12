# SPDX-FileCopyrightText: 2026 yangbobo2021
"""External status evidence. Recording a consequential decision never approves it."""

from datetime import UTC

from django.db.models import Q
from django.utils import timezone

from ..access import Conflict, record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import canonical_digest, ensure
from ..duty.models import DutyNotice
from ..duty.reconcile import OPEN
from ..entries.common import todo
from ..entries.models import Entry
from ..records import ensure_open
from . import handoff
from .models import Filing, FilingEvent
from .policy import FILINGS

KINDS = {
    "sent": "实际递交|Submitted",
    "ack": "代理已收件|Broker receipt",
    "registered": "系统登记|System registration",
    "accepted": "正式受理|Accepted",
    "query": "补料通知|Request for documents",
    "held": "查验或暂停|Hold",
    "answer": "已回复补料|Response sent",
    "released": "同意放行|Release of goods",
    "cleared": "完成清关|Cleared",
    "combined": "明确同时放行和清关|Explicit joint release and clearance",
    "refused": "退回申报|Refusal",
    "withdraw": "已申请撤销|Withdrawal requested",
    "cancelled": "正式撤销|Cancellation confirmed",
    "amend": "更正重报依据|Basis for amendment",
}
REVIEW = {"released", "cleared", "combined", "refused", "cancelled", "amend"}
SUSPENDING = {"held", "query", "withdraw", "cancelled", "amend", "refused"}
AWAITING = ("sent", "registered", "accepted", "held", "query")
ACTIVE = (*AWAITING, "released", "cleared")
NEXT = {
    "sent": ("approved",),
    "ack": ("sent",),
    "registered": ("sent",),
    "accepted": ("sent", "registered", "query", "held"),
    "query": ACTIVE,
    "held": ACTIVE,
    "answer": ("query", "held"),
    "released": AWAITING,
    "cleared": ("released",),
    "combined": AWAITING,
    "refused": AWAITING,
    "withdraw": AWAITING,
    "cancelled": ACTIVE,
    "amend": ACTIVE,
}
STATUS = {
    "recorded": "记录|Recorded",
    "review": "待核实|Awaiting review",
    "approved": "已核实|Verified",
    "declined": "未采信|Declined",
}


def pending(f):
    return (
        f.events.filter(status="review")
        .select_related("document", "actor__user")
        .defer("document__data", "document__text")
        .first()
    )


def choices(f):
    waiting = pending(f)
    return {
        k: v
        for k, v in KINDS.items()
        if k != "sent"
        and f.state in NEXT[k]
        and (not waiting or k in ("held", "query"))
        and (
            k != "ack" or f.profile.channel == "broker" and not f.events.filter(kind="ack").exists()
        )
    }


def digest(f, event):
    return canonical_digest(
        f.digest,
        event.kind,
        event.previous,
        event.message_id,
        event.at.astimezone(UTC).isoformat(),
        event.authority_ref,
        event.document_id,
        event.file_version,
        event.source_digest,
        event.actor_id,
        event.code,
        event.channel,
        event.evidence,
    )


def check_time(f, at):
    ensure(at <= timezone.now(), "实际回执或递交时间不得在未来。")
    latest = f.events.exclude(status="declined").order_by("-at", "-pk").first()
    if latest:
        ensure(latest.at <= at, "回执早于当前记录，请先核对外部事件顺序。")
    if f.state == "approved":
        ensure(f.reviewed_at and f.reviewed_at <= at, "实际递交时间早于本次交接复核。")


def check_reference(f, kind, ref):
    if kind in ("accepted", "released", "cleared", "combined", "amend"):
        ensure(ref, "请核对官方受理编号。")
    if kind in ("sent", "ack"):
        ensure(not ref, "收发记录不能设置官方受理编号。")
    if not ref:
        return
    if f.authority_ref:
        ensure(ref == f.authority_ref, "与本次递交的官方编号不符。")
    e = f.entry
    if (
        Entry.objects.filter(
            workspace=e.workspace_id, jurisdiction=e.jurisdiction, authority_ref__iexact=ref
        )
        .exclude(pk=e.pk)
        .exists()
        or Filing.objects.filter(
            workspace=e.workspace_id, entry__jurisdiction=e.jurisdiction, authority_ref__iexact=ref
        )
        .exclude(entry=e)
        .exists()
    ):
        raise Conflict("该法域已有其他申报使用此编号。")


def check_doc(f, ev):
    if ev.document_id:
        d = ev.document
        ensure(
            d.shipment_id == f.entry.shipment_id
            and d.reviewed_by_id
            and not d.archived_reason
            and d.version == ev.file_version,
            "回执或补料单证有变，请核查。",
        )
    elif ev.kind == "answer":
        ensure(False, "补料回复须附本票已核实文件。")


def tax_check(req, e, kind):
    notices = DutyNotice.objects.filter(
        workspace=e.workspace_id, run__revision__entry=e, state__in=OPEN
    )
    if e.state != "void":
        notices = notices.exclude(
            run__revision__revision=e.revision, entry_ref__iexact=e.authority_ref
        )
    if kind in ("refused", "amend"):
        notices = DutyNotice.objects.filter(
            workspace=e.workspace_id, run__revision__entry=e, state__in=OPEN
        )
    for n in notices:
        request_action(
            req,
            route("duty-notices", n.pk),
            "tax-filing",
            e.shipment.number + " · 税单与申报版本待核对",
            "请对照实际申报号和更正记录办理原税单调整。",
            shipment=e.shipment,
        )


def process(req, f, ev):
    e = f.entry
    v = f.revision
    kind = ev.kind
    status = {
        "amend": "replaced",
        "combined": "cleared",
        "withdraw": "held",
        "answer": f.state,
        "ack": f.state,
    }.get(kind, kind)
    ref = ev.authority_ref or f.authority_ref
    target = {
        "registered": "sent",
        "replaced": "correction",
        "refused": "correction",
        "cancelled": "void",
        "cleared": "released",
    }.get(status, status)
    update = {}
    if kind == "sent":
        update["submitted_at"] = ev.at
    if kind in ("released", "combined"):
        update["released_at"] = ev.at
    if kind in ("cleared", "combined"):
        update["cleared_at"] = ev.at
    if kind in SUSPENDING and status not in ("replaced", "cancelled", "refused"):
        update.update(released_at=None, cleared_at=None)
    revise(f, state=status, authority_ref=ref, **update)
    terminal = target in ("correction", "void")
    revise(
        e,
        state=target,
        authority_ref=ref or e.authority_ref,
        released_at=f.released_at if target == "released" else None,
        cleared_at=f.cleared_at if target == "released" else None,
        change_reason=ev.evidence if terminal else e.change_reason,
    )
    revise(
        v,
        status=status if target == "correction" else target,
        end_reason=ev.evidence if terminal else "",
    )
    revise(ev, result=status)
    handoff.task(req, f)
    if terminal:
        todo(req, e)
    if target == "void":
        from ..entries.impact import finish

        finish(req, e, ev.evidence)
    if ref or terminal:
        tax_check(req, e, kind)
    record_event(
        req,
        e,
        "filing_result",
        filing=f.number,
        kind=kind,
        receipt=ev.message_id,
        outcome=status,
        version=v.revision,
    )


def receive(board, f, d, *, channel="manual", source_digest="", claimed=False):
    req = board.req
    ensure_open(f.entry.shipment)
    kind = d["kind"]
    ensure(f.state in NEXT[kind], "请核对当前申报进度及回执类型。")
    if kind == "sent":
        handoff.verify(f, current=not claimed)
    else:
        handoff.verify(f, current=False)
        ensure(kind in choices(f), "请先核实上一份回执和当前状态。")
    ensure(f.entry.revision == f.revision.revision, "交接版本已替代。")
    message = d["message_id"]
    prior = FilingEvent.objects.filter(
        workspace=f.workspace_id, message_id__iexact=message
    ).exclude(status="declined")
    ensure(
        not prior.filter(
            Q(filing=f) | Q(filing__profile__authority=f.profile.authority, kind=kind)
        ).exists(),
        "消息编号已登记。",
    )
    check_time(f, d["at"])
    check_reference(f, kind, d.get("authority_ref", ""))
    doc = d.get("document")
    if previous := pending(f):
        revise(
            previous,
            status="declined",
            decision="Superseded by " + message,
            reviewed_at=timezone.now(),
        )
        resolve_action(req, route(FILINGS, f.pk), "filing-review", message)
    ev = FilingEvent(
        workspace=board.ws,
        filing=f,
        previous=f.state,
        result=f.state,
        actor=req.member,
        channel=channel,
        source_digest=source_digest or (doc.checksum if doc else ""),
        file_version=doc.version if doc else None,
        status="review" if kind in REVIEW else "recorded",
        **d,
    )
    check_doc(f, ev)
    ev.fingerprint = digest(f, ev)
    ev.save()
    if kind in REVIEW:
        if kind in SUSPENDING:
            # A reported cancellation or correction is reason to pause delivery immediately.
            revise(f, state="held")
            revise(f.entry, state="held")
            revise(f.revision, status="held")
        handoff.task(req, f)
        request_action(
            req,
            route(FILINGS, f.pk),
            "filing-review",
            f.entry.shipment.number + " · 核实海关决定",
            "请由另一位主管对照回执、受理号和事件时间核实。",
            shipment=f.entry.shipment,
        )
    else:
        process(req, f, ev)
    record_event(
        req, ev, "filing_message", message, kind=kind, fingerprint=ev.fingerprint, filing=f.number
    )
    return ev


def decide(board, f, d):
    req = board.req
    ensure_open(f.entry.shipment)
    ev = pending(f)
    ensure(ev and ev.actor_id != req.member.pk, "请由另一位主管核实待审回执。")
    if ev.fingerprint != digest(f, ev):
        raise Conflict("原回执摘要不一致。")
    yes = d["decision"] == "accept"
    if yes:
        handoff.verify(f, current=False)
        check_doc(f, ev)
        check_reference(f, ev.kind, ev.authority_ref)
    revise(
        ev,
        status="approved" if yes else "declined",
        reviewer=req.member,
        reviewed_at=timezone.now(),
        decision=d["evidence"],
    )
    resolve_action(req, route(FILINGS, f.pk), "filing-review", d["evidence"])
    if yes:
        process(req, f, ev)
    else:
        # Declining a purported cancellation never reinstates a previous permission.
        handoff.task(req, f)
    record_event(req, ev, "verify_filing", ev.message_id, status=ev.status, reason=d["evidence"])


def verify_release(f):
    """Ensure the operational release derives from another operator's verified message."""
    handoff.verify(f, current=False)
    grant = clear = False
    for ev in f.events.filter(
        status="approved", kind__in=("released", "cleared", "combined")
    ).order_by("-id"):
        if (
            not ev.reviewer_id
            or not ev.reviewed_at
            or ev.actor_id == ev.reviewer_id
            or ev.authority_ref != f.authority_ref
            or digest(f, ev) != ev.fingerprint
        ):
            raise Conflict("请核对放行决定及复核人。")
        if ev.kind in ("released", "combined") and ev.at == f.released_at:
            grant = True
        if ev.kind in ("cleared", "combined") and ev.at == f.cleared_at:
            clear = True
    ensure(grant and (not f.cleared_at or clear), "请核对实际放行和清关回执。")

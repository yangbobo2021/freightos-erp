# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import datetime
from hashlib import sha256

from django.db.models import Max
from django.utils import timezone
from rest_framework.exceptions import APIException

from ..access import Conflict, record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..borders import decisions
from ..records import ensure_open
from . import notifications
from .models import CDSAction, CDSNotice

INBOX = "cds-notices"
STATES = {
    "fetching": "原文待取|Awaiting download",
    "pending": "待核验|Review",
    "exception": "资料异常|Exception",
    "applied": "已处理|Processed",
    "resolved": "专项核实|Reconciled",
}
UNREAD = ("fetching", "pending", "exception")


def tasks(req, n):
    path = route(INBOX, n.pk)
    resolve_action(req, path, "cds-notice", n.state)
    if n.state in UNREAD:
        e = n.transmission.filing.entry
        request_action(
            req,
            path,
            "cds-notice",
            e.shipment.number + " · CDS " + STATES[n.state].split("|")[0],
            "请核实通知及其对当前申报的影响。",
            shipment=e.shipment,
            urgent=True,
        )


def block(e):
    ensure(
        not CDSNotice.objects.filter(transmission__filing__entry=e, state__in=UNREAD).exists(),
        "仍有未核实的 CDS 通知。",
    )


def begin(board, m, reference, source):
    ensure(m.state == "sent" and m.conversation, "请核实报文及会话。")
    ensure(not m.notices.filter(reference=reference).exists(), "该通知编号已存在。")
    n = board.add(
        CDSNotice,
        "RES",
        transmission=m,
        reference=reference,
        received_by=board.req.member,
        source=source,
    )
    revise(m)
    tasks(board.req, n)
    record_event(board.req, n, "cds_notice", transmission=m.number, origin=source)
    return n


def store(board, n, xml):
    ensure(n.state == "fetching", "已有通知原文。")
    ensure(isinstance(xml, bytes) and 0 < len(xml) <= 4_000_000, "原文必须为 4 MB 以内的 XML。")
    m = n.transmission
    checksum = sha256(xml).hexdigest()
    parts = []
    issue = ""
    try:
        ensure(
            not m.notices.exclude(pk=n.pk)
            .filter(checksum=checksum)
            .exclude(state="resolved")
            .exists(),
            "该通知原文已在本地。",
        )
        parts = notifications.inspect(xml, m)
    except APIException as exc:
        issue = " ".join(str(v) for v in exc.detail)[:600]
    revise(
        n,
        received_at=timezone.now(),
        checksum=checksum,
        xml=xml,
        parts=parts,
        state="pending" if parts else "exception",
        issues=issue,
        next_at=datetime.fromisoformat(parts[0]["issued"]) if parts else None,
    )
    tasks(board.req, n)
    record_event(board.req, n, "cds_received", sha256=checksum, messages=len(parts), state=n.state)
    return n


def verify(n):
    raw = bytes(n.xml)
    if sha256(raw).hexdigest() != n.checksum:
        raise Conflict("通知原文摘要不符。")
    return raw


def process(board, n, d):
    m = n.transmission
    f = m.filing
    ensure_open(f.entry.shipment)
    data = notifications.inspect(verify(n), m)
    if data != n.parts:
        raise Conflict("通知解析发生变化，请核实模式。")
    p = data[n.cursor]
    identifier = p["message"]
    prior = CDSAction.objects.filter(notice__transmission=m)
    ensure(not prior.filter(message=identifier).exists(), "该业务通知已经核验。")
    latest = prior.aggregate(last=Max("edition"))["last"] or 0
    ensure(not latest or p["edition"] >= latest, "通知版本早于已核实版本。")
    ensure(
        not m.notices.filter(state="pending", next_at__lt=n.next_at).exists(),
        "请先核实更早的同会话通知。",
    )
    kind = notifications.target(f, p)
    ev = None
    if kind == "refused":
        ensure(d["initial"], "请确认拒收针对初次申报本身，附加报文的拒绝须另行核实。")
    if kind != "advice":
        at = datetime.fromisoformat(p["issued"])
        if at == m.started_at.replace(microsecond=0):
            at = m.started_at
        ev = decisions.receive(
            board,
            f,
            dict(
                kind=kind,
                at=at,
                authority_ref=p["mrn"],
                message_id=identifier,
                code=p["symbol"],
                evidence=d["evidence"],
            ),
            channel="cds",
            source_digest=n.checksum,
        )
    board.add(
        CDSAction,
        notice=n,
        position=n.cursor + 1,
        edition=p["edition"],
        message=identifier,
        target=kind,
        actor=board.req.member,
        evidence=d["evidence"],
        event=ev,
    )
    cursor = n.cursor + 1
    active = cursor < len(data)
    revise(
        n,
        cursor=cursor,
        state="pending" if active else "applied",
        next_at=datetime.fromisoformat(data[cursor]["issued"]) if active else None,
    )
    tasks(board.req, n)
    record_event(board.req, m, "cds_process", notice=n.number, position=cursor, target=kind)


def resolve(board, n, d):
    ensure(n.state in ("pending", "exception"), "请先取回原文。")
    verify(n)
    ensure(n.received_by_id != board.req.member.pk, "请由另一位主管核实。")
    board.add(
        CDSAction,
        notice=n,
        position=n.cursor + 1,
        target=d["resolution"],
        actor=board.req.member,
        evidence=d["evidence"],
    )
    revise(n, state="resolved", next_at=None)
    tasks(board.req, n)
    record_event(
        board.req, n.transmission, "cds_specialist", notice=n.number, action_taken=d["resolution"]
    )

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""An electronic presentation is not a signed original or a physical transfer."""

import base64
from hashlib import sha256

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import canonical_digest, ensure
from ..controls.registers import independent
from ..rail import common as c
from ..rail import notes
from . import eurasia, mainland
from . import reconciliation as compare
from .models import RailHandover, RailOriginal

SEND = "rail-handovers"
COPY = "rail-originals"
ACTIVE = ("sent", "disputed")
PENDING = ("draft", "ready", *ACTIVE, "matched")
CHANNELS = {
    "95306": "95306 外部办理|External 95306",
    "partner": "承运方约定|Carrier arrangement",
    "border": "联运伙伴交换|Interline exchange",
}
STATES = {
    "draft": "待复核|Pending review",
    "rejected": "已退回|Rejected",
    "ready": "待交出|Ready",
    "sent": "待回件|Awaiting return",
    "disputed": "有差异|Check differences",
    "matched": "待签认|Awaiting acceptance",
    "accepted": "已签认|Accepted",
    "void": "已撤销|Cancelled",
}
INCOMING = {k: STATES[k] for k in ("draft", "rejected", "matched", "accepted", "void")}


def checksum(data):
    return sha256(bytes(data)).hexdigest()


def manage(board, r):
    follow = isinstance(r, RailOriginal)
    name = COPY if follow else SEND
    owner = r.handover if follow else r
    task = route(name, r.pk)
    resolve_action(board.req, task, "rail-file", r.state)
    if follow:
        title = {"draft": "核对承运回件和原文差异", "matched": "登记电子运单正式签认"}.get(r.state)
    else:
        title = {
            "draft": "复核电子交接约定",
            "ready": "核实交出凭据",
            "sent": "跟进运单回件",
            "disputed": "核实运单回件差异",
        }.get(r.state)
    if title:
        request_action(
            board.req,
            task,
            "rail-file",
            r.number + " · " + title,
            shipment=owner.note.plan.order.shipment,
            urgent=r.state == "disputed",
        )


def available(n):
    return (
        n.medium == "electronic" and n.profile in ("cn", *eurasia.ROOTS) and n.state == "verified"
    )


def validate(n, partner, channel):
    ensure(available(n), "须使用已核对且待签认的电子运单。")
    ensure(partner.active and n.issuer.active, "伙伴或签发方不可用。")
    ensure(
        channel in (("95306", "partner") if n.profile == "cn" else ("border", "partner")),
        "该办理渠道与运单范围不符。",
    )
    if channel == "95306":
        ensure(n.issuer_id == partner.pk, "请按境内承运企业登记。")
    notes.fresh(n)


def bundle(n, partner, channel, agreement, mandate, authority):
    validate(n, partner, channel)
    if n.profile == "cn":
        profile = dict(channel=channel, partner=partner.name, agreement=agreement)
        rows = mainland.items(n, profile)
        fmt = "xlsx"
        data = None
    else:
        rows, data = eurasia.prepare(n, authority)
        fmt = "xml"
    source = canonical_digest(
        n.digest,
        n.predecessor.digest if n.predecessor_id else "",
        partner.pk,
        partner.name,
        channel,
        agreement,
        mandate,
        authority,
        rows,
    )
    return source, fmt, rows, data


def present(board, n, d):
    ensure(not n.handovers.filter(state__in=PENDING).exists(), "此版运单已有待办交接。")
    controls = {k: d[k] for k in ("partner", "channel", "agreement", "mandate")}
    authority = {k: v for k, v in d.items() if k not in (*controls, "evidence")}
    if authority.get("contracted"):
        authority["contracted"] = str(authority["contracted"])
    source, fmt, rows, data = bundle(n, **controls, authority=authority)
    if fmt == "xlsx":
        data = mainland.workbook(rows)
    item = board.add(
        RailHandover,
        "RHF",
        note=n,
        **controls,
        issued=timezone.now(),
        authority=authority,
        source=source,
        format=fmt,
        file=data,
        checksum=checksum(data),
        coverage=rows,
        author=board.req.member,
        evidence=d["evidence"],
    )
    record_event(board.req, item, "prepare", reference=n.reference, checksum=item.checksum)
    manage(board, item)
    return SEND, item


def current(h):
    source, fmt, rows, data = bundle(
        h.note, h.partner, h.channel, h.agreement, h.mandate, h.authority
    )
    ensure(
        source == h.source
        and h.format == fmt
        and checksum(h.file) == h.checksum
        and rows == h.coverage,
        "交接原文或来源已变。",
    )
    if data is not None:
        ensure(bytes(h.file) == data, "原交接 XML 与源单不一致。")
    else:
        ensure(
            not compare.structured(h, bytes(h.file), "xlsx", "")["issues"], "交接表内容与运单不符。"
        )


def verify(board, h, d):
    independent(board, h)
    ok = d["decision"] == "accept"
    if ok:
        current(h)
    revise(
        h, state="ready" if ok else "rejected", reviewer=board.req.member, decision=d["evidence"]
    )
    manage(board, h)


def trace(board, d):
    return dict(d, at=d["at"].isoformat(), actor=board.req.member.user.username)


def send(board, h, d):
    c.chronological(d["at"], h.issued)
    current(h)
    revise(
        h,
        sent=d["at"],
        actor=board.req.member,
        reference=d["reference"],
        dispatch=trace(board, d),
        state="sent",
    )
    manage(board, h)


def cancel(board, h, d):
    ensure(not h.originals.filter(state="draft").exists(), "请先核实未决回件。")
    when = h.originals.order_by("-received").values_list("received", flat=True).first()
    c.chronological(d["at"], when or h.sent or h.issued)
    if h.sent:
        independent(board, h)
        ensure(d["reference"] != h.reference, "请提供独立的退回或撤销记录。")
    approved = h.originals.filter(state="matched").first()
    if approved:
        revise(approved, state="void", reason=d["evidence"])
        record_event(board.req, approved, "cancel", reference=d["reference"])
        manage(board, approved)
    revise(h, cancellation=trace(board, d), state="void", reason=d["evidence"])
    revise(h.note)
    manage(board, h)


def report(h, data, fmt, doc, reference):
    if doc:
        ensure(
            doc.shipment_id == h.note.plan.order.shipment_id
            and doc.reviewed_by_id
            and not doc.archived_reason
            and doc.checksum == checksum(doc.data)
            and not data
            and fmt == "document",
            "请核对关联原件。",
        )
        result = compare.extract(h, doc, reference)
        original = doc.checksum
    else:
        result = compare.structured(h, data, fmt, reference)
        original = checksum(data)
    return original, result, canonical_digest(h.source, reference, original, result)


def receive(board, h, d, fmt):
    current(h)
    doc = d.get("document")
    raw = d.pop("input", "")
    try:
        if fmt == "sheet":
            fmt = "xlsx" if raw.startswith("xlsx:") else "csv"
        data = base64.b64decode(raw[5:], validate=True) if fmt == "xlsx" else raw.encode()
    except ValueError as exc:
        raise ValidationError("请核对回件编码。") from exc
    latest = h.originals.order_by("-received").values_list("received", flat=True).first()
    c.chronological(d["received"], latest or h.sent)
    ensure(d["reference"] != h.reference, "回件编号与交出编号须分别登记。")
    ensure(not h.originals.filter(state__in=("draft", "matched")).exists(), "请先核实已收回件。")
    ensure(not h.originals.filter(reference=d["reference"]).exists(), "回件编号重复。")
    original, findings, signature = report(h, data, fmt, doc, d["reference"])
    ensure(original != h.checksum, "请提供对方回件。")
    ensure(
        not RailOriginal.objects.filter(
            workspace=board.ws, checksum=original, state__in=("draft", "matched", "accepted")
        ).exists(),
        "此回件已经登记。",
    )
    r = board.add(
        RailOriginal,
        "ROR",
        handover=h,
        author=board.req.member,
        format=fmt,
        checksum=original,
        file=data,
        report=signature,
        findings=findings,
        **d,
    )
    if findings["blocked"]:
        revise(h, state="disputed")
    resolve_action(board.req, route(SEND, h.pk), "rail-file", r.number)
    record_event(
        board.req, r, "receive", handover=h.number, checksum=original, counts=findings["counts"]
    )
    manage(board, r)
    return COPY, r


def recheck(r):
    h = r.handover
    current(h)
    original, result, signature = report(h, bytes(r.file), r.format, r.document, r.reference)
    ensure(
        r.checksum == original and result == r.findings and signature == r.report,
        "回件凭据或核对结果已变。",
    )
    ensure(not result["blocked"], "回件与原单有冲突，请退回核实。")


def verify_copy(board, r, d):
    independent(board, r)
    h = r.handover
    ensure(h.state in ACTIVE, "本次交接已结束。")
    ok = d["decision"] == "accept"
    if ok:
        recheck(r)
        if r.document_id:
            ensure(d["supplement"], "请记录逐项核实原件及未识别项目的依据。")
    revise(
        r,
        state="matched" if ok else "rejected",
        reviewer=board.req.member,
        approved=timezone.now(),
        decision=d["evidence"],
        supplement=d["supplement"],
    )
    revise(h, state="matched" if ok else "disputed")
    record_event(board.req, h, "review_copy", reply=r.number, state=r.state)
    manage(board, h)
    manage(board, r)


def adopt(board, r, d):
    h = r.handover
    ensure(h.state == "matched" and r.state == "matched", "请先独立核对回件。")
    recheck(r)
    c.chronological(d["at"], h.sent)
    ensure(d["at"] <= r.received, "承运方签认时刻不能晚于该份签认凭据的实际接收。")
    n = h.note
    notes.accept(
        board,
        n,
        dict(
            at=d["at"],
            reference=r.reference,
            signature=r.signature,
            original=r.custody,
            counterparty=r.counterparty,
            evidence=d["evidence"],
        ),
        returned=r,
    )
    revise(h, state="accepted")
    revise(r, state="accepted")
    record_event(
        board.req,
        n,
        "accept_original",
        receipt=r.number,
        reference=r.reference,
        checksum=r.checksum,
    )
    record_event(board.req, h, "accepted", receipt=r.number)
    manage(board, r)
    return c.NOTES, n


def gate(n, returned=None):
    h = n.handovers.filter(state__in=PENDING).first()
    if h:
        ensure(
            returned and returned.handover_id == h.pk and h.state == "matched",
            "请先处理电子交接，并从核实后的回件登记签认。",
        )
    else:
        ensure(returned is None, "电子交接已失效。")


def revoke(board, n, d):
    gate(n)
    for h in n.handovers.filter(state="accepted"):
        original = h.originals.get(state="accepted")
        c.chronological(d["at"], original.received)
        revise(h, state="void", reason=d["evidence"], cancellation=trace(board, d))
        revise(original, state="void", reason=d["evidence"])
        record_event(board.req, h, "revoke", reference=d["reference"])
        record_event(board.req, original, "revoke", reference=d["reference"])


def protect(doc):
    ensure(
        not doc.rail_originals.filter(state__in=("draft", "matched", "accepted")).exists(),
        "电子运单回件仍在使用中。",
    )

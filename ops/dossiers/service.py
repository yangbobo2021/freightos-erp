# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Evidence and immutable handovers shared across modes."""

from django.utils import timezone

from ..access import Conflict, record_event, revise
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..checks import discrepancies
from ..localization import message as localized
from ..models import Stage
from ..movement import itinerary, reached
from .common import CERTIFICATES, pack_path, shipment_facts, verify


def items(p):
    return (
        p.items.exclude(state="void")
        .select_related("document", "certificate__document", "certificate__shipment")
        .defer(
            "document__data",
            "document__text",
            "certificate__document__data",
            "certificate__document__text",
        )
    )


def update(req, p, state, evidence, **changes):
    revise(p, state=state, **changes)
    from ..brokerage.service import on_pack
    from ..dispatches.service import pack_changed

    on_pack(req, p)
    pack_changed(req, p)
    resolve_action(req, pack_path(p), "handover", evidence)
    if state not in ("complete", "void"):
        request_action(
            req,
            pack_path(p),
            "handover",
            {
                "collect": "补齐交接文件",
                "review": "复核交单批次",
                "ready": "登记文件交接",
                "sent": "核对交单回执",
                "change": "补正交单资料",
            }[state]
            + " · "
            + p.number,
            p.recipient + " · " + p.shipment.number,
            shipment=p.shipment,
            owner=p.owner if state != "review" else None,
            due=p.due,
            urgent=state == "change",
        )


def check_attachment(row, when):
    d = row.document
    ensure(
        d and not d.archived_reason and d.reviewed_by_id,
        localized("{0} · 请选择已复核的本票原件。", row.name),
    )
    ensure(row.dossier.shipment_id == d.shipment_id, "文件不属于本票。")
    if row.kind in CERTIFICATES:
        c = row.certificate
        ensure(
            c and c.kind == row.kind and c.document_id == d.pk and c.shipment_id == d.shipment_id,
            localized("{0} · 请核对证书类型及关联原件。", row.name),
        )
        if row.country:
            ensure(
                row.country == c.country,
                localized("{0} · 请核对所需原产地与证明范围。", row.name),
            )
        verify(c, when)
    else:
        ensure(
            row.kind == d.kind and not row.certificate_id,
            localized("{0} · 请核对单证类型。", row.name),
        )


def capture(p, when):
    entries = []
    seen = set()
    for row in items(p):
        check_attachment(row, when)
        d = row.document
        c = row.certificate
        ensure(d.checksum not in seen, "同一原件不能在同批重复列入，请调整份数。")
        seen.add(d.checksum)
        entries.append(
            dict(
                item=row.pk,
                name=row.name,
                kind=row.kind,
                **({"country": row.country} if row.country else {}),
                originals=row.originals,
                copies=row.copies,
                document=d.pk,
                number=d.number,
                filename=d.filename,
                checksum=d.checksum,
                version=d.version,
                certificate=c.reference if c else "",
                certificate_version=c.version if c else None,
            )
        )
    ensure(entries, "请至少列入一项凭据。")
    ensure(not discrepancies(p.shipment), "请先解决本票的文件差异。")
    return {
        "shipment": shipment_facts(p.shipment),
        "items": entries,
        "recipient": p.recipient,
        "direction": p.direction,
        "purpose": p.purpose,
        "medium": p.medium,
    }


def check(p, when, h=None):
    h = h or p.history.first()
    if not h or h.snapshot["contents"] != capture(p, when):
        raise Conflict(localized("{0} · 交接资料已变更，请对照旧版重审。", p.number))
    return h


def invalidate(req, p, explanation, ids=None):
    if p.state == "void":
        return
    h = p.history.first()
    if h and h.state in ("review", "ready", "sent"):
        revise(
            h,
            state="change",
            receipts=h.receipts + [dict(action="invalidate", authority=explanation)],
        )
    for row in p.items.exclude(state="void"):
        if ids is None or row.pk in ids:
            revise(row, state="returned", receipt=explanation, received_at=None)
        elif row.state == "sent":
            revise(row, state="ready")
    update(req, p, "change", explanation)
    record_event(req, p, "needs_correction", reason=explanation, items=sorted(ids or []))


def on_document(req, doc):
    from ..brokerage.service import on_document as broker_document
    from .declaration import on_document as declaration_source

    declaration_source(req, doc)
    broker_document(req, doc)
    related = (
        doc.deliverables.exclude(state="void")
        .exclude(dossier__state="void")
        .select_related("dossier")
    )
    by_pack = {}
    for row in related:
        by_pack.setdefault(row.dossier, set()).add(row.pk)
    for p, keys in by_pack.items():
        invalidate(req, p, "单证版本变更 · " + doc.number, keys)


def guard(job, target, day=None):
    active = job.dossiers.exclude(state="void")
    certificates = job.trade_certificates.exclude(state__in=("void", "revoked"))
    if target == Stage.CANCELLED:
        ensure(
            not active.exists() and not certificates.exists(), "请先核对撤销本票交单和证明申请。"
        )
        return
    when = day or timezone.localdate()
    for p in active.select_related("shipment"):
        if p.gate == target or target == Stage.CLOSED or reached(job, p.gate):
            ensure(p.state == "complete", localized("{0} · 约定交单尚未收妥。", p.number))
            for item in p.items.exclude(state="void"):
                ensure(
                    item.state == "accepted"
                    and item.received_at
                    and timezone.localdate(item.received_at) <= when,
                    localized("{0} · 事件日早于交接回执。", p.number),
                )
            actual = (
                job.milestones.filter(stage=p.gate).order_by("-pk").first()
                if p.gate != target
                else None
            )
            check(p, actual.occurred_on if actual else when)
    if target == Stage.CLOSED:
        ensure(not certificates.exclude(state="verified").exists(), "本票仍有未完成的证明申请。")


def gate_fields(job, gate):
    ensure(
        gate in itinerary(job.direction) and not reached(job, gate),
        "请选用本票后续实际存在的节点。",
    )

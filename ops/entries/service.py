# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Declaration workflow. Independent review freezes a version, never a customs result."""

from django.utils import timezone

from ..access import Conflict, record_event, revise
from ..boards.freight import canonical_digest, ensure
from ..records import ensure_open
from . import impact
from .common import HEADER_KEYS, check_header, todo
from .matching import changed, prepare
from .models import Entry, EntryItem, EntryRevision, TradeInvoice
from .validation import capture, fresh, verify_items


def begin(board, d):
    job = d["shipment"]
    ensure_open(job)
    check_header(job, d["jurisdiction"], d["flow"], d)
    active = job.entries.filter(jurisdiction=d["jurisdiction"], flow=d["flow"]).exclude(
        state="void"
    )
    ensure(
        not active.exists() or (d["partial"] and not active.filter(partial=False).exists()),
        "同一申报范围已有全票或分票申报，请先核对原申请。",
    )
    e = board.add(Entry, "DEC", author=board.req.member, editor=board.req.member, **d)
    todo(board.req, e)
    record_event(board.req, job, "entry", job.number, entry=e.number)
    return e


def edit(board, e, d):
    ensure_open(e.shipment)
    check_header(e.shipment, e.jurisdiction, e.flow, d)
    if not d["partial"]:
        ensure(
            not e.shipment.entries.filter(jurisdiction=e.jurisdiction, flow=e.flow)
            .exclude(pk=e.pk)
            .exclude(state="void")
            .exists(),
            "本票存在其他分票申报，不能变更为全票。",
        )
    before = {k: str(getattr(e, k)) for k in HEADER_KEYS if getattr(e, k) != d[k]}
    revise(e, editor=board.req.member, **d)
    todo(board.req, e)
    record_event(board.req, e, "entry_header", before=before, evidence=d["evidence"])


def remove(req, inv, reason):
    revise(inv, void_reason=reason)
    record_event(req, inv, "void_invoice", inv.reference, reason=reason)


def save_bill(board, e, d):
    ensure_open(e.shipment)
    doc = d["document"]
    token = d.pop("snapshot")
    prior = d.get("replaced")
    if prior:
        ensure(d["correction"], "更换已登记发票须说明原因。")
    if token:
        proposal, values = prepare(e, doc, prior)
        if values["snapshot"] != token:
            raise Conflict("发票版本、货项或参考历史已变动，请重新匹配。")
        revised = changed(proposal, d)
        proposal["revised"] = revised
        ensure(not revised or d["correction"], "请说明对照原件后调整的原因。")
        ensure(
            not any(
                k in ("country", "hs", "balance") or k.startswith("conflict:")
                for n, k in proposal["issues"]
            )
            or d["correction"],
            "原件字段存在冲突，请补充复核依据。",
        )
    else:
        proposal = {}
    if prior:
        remove(board.req, prior, d["correction"])
    ref = d["reference"]
    sibling = TradeInvoice.objects.filter(
        entry__shipment=e.shipment,
        entry__jurisdiction=e.jurisdiction,
        entry__flow=e.flow,
        void_reason="",
    ).exclude(entry__state="void")
    ensure(
        not sibling.filter(document=doc).exists()
        and not sibling.filter(reference__iexact=ref).exists(),
        "同一申报范围已登记此发票或发票号。",
    )
    verify_items(e, d)
    rows = d.pop("items")
    inv = board.add(
        TradeInvoice,
        entry=e,
        file_version=doc.version,
        author=board.req.member,
        proposal=proposal,
        **d,
    )
    EntryItem.objects.bulk_create([EntryItem(workspace=board.ws, invoice=inv, **x) for x in rows])
    revise(e, editor=board.req.member)
    record_event(
        board.req,
        inv,
        "review_invoice",
        ref,
        entry=e.number,
        document=doc.number,
        items=len(rows),
        assisted=bool(proposal),
        correction=d["correction"],
        evidence=inv.evidence,
    )


def submit(board, e, d):
    ensure_open(e.shipment)
    data = capture(e)
    signed = canonical_digest(data)
    revision = e.revision + 1
    board.add(
        EntryRevision,
        entry=e,
        revision=revision,
        author=board.req.member,
        payload=data,
        digest=signed,
        evidence=d["evidence"],
        prior_ref=e.authority_ref,
    )
    revise(e, state="review", revision=revision)
    todo(board.req, e)
    record_event(board.req, e, "entry_version", revision=revision, digest=signed)


def review(board, e, d):
    ensure_open(e.shipment)
    v = e.versions.first()
    user = board.req.member
    ensure(
        user.pk not in (e.author_id, e.editor_id, v.author_id)
        and not e.invoices.filter(void_reason="", author=user).exists(),
        "请由未参与本版制单的另一位复核人员处理。",
    )
    ok = d["decision"] == "accept"
    if ok:
        fresh(e, v)
        impact.finish(board.req, e, d["evidence"])
    revise(
        v,
        status="approved" if ok else "rejected",
        reviewer=user,
        reviewed_at=timezone.now(),
        review=d["evidence"],
    )
    revise(e, state="approved" if ok else "correction", change_reason="" if ok else d["evidence"])
    todo(board.req, e)


def recall(board, e, reason, cancel=False):
    from ..borders.policy import RETIRED

    ensure_open(e.shipment)
    ensure(not e.filings.exclude(state__in=RETIRED).exists(), "请先处理本版的申报交接。")
    if cancel:
        impact.finish(board.req, e, reason)
        ensure(not e.authority_ref, "已有外部受理号，请按原渠道核对撤单结果。")
    v = e.versions.first()
    if v and e.state in ("review", "approved"):
        revise(v, status="recalled", end_reason=reason)
    revise(e, state="void" if cancel else "correction", change_reason=reason)
    todo(board.req, e)

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Freeze and recheck each hand-off, including the reviewed original documents."""

from django.utils import timezone

from ..access import Conflict, record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import canonical_digest, ensure
from ..entries.common import detail_path, todo
from ..entries.validation import attrs
from ..models import Document
from . import policy as rules
from .models import Filing, FilingSource
from .preparation import normalize

STATES = {
    "draft": "待补充|Local details",
    "review": "待复核|Review",
    "approved": "待递交|Ready",
    "abandoned": "已撤回|Recalled",
    "returned": "退回|Returned",
    "sent": "已递交|Submitted",
    "registered": "已登记|Registered",
    "accepted": "已受理|Accepted",
    "query": "待补料|Documents required",
    "held": "查验中|Under examination",
    "released": "已放行|Released",
    "cleared": "已清关|Cleared",
    "refused": "申报退回|Refused",
    "cancelled": "正式撤销|Cancelled",
    "replaced": "已更正|Replaced",
}
DRAFTS = ("draft", "review", "approved")


def task(req, f):
    path = route(rules.FILINGS, f.pk)
    resolve_action(req, path, "filing", f.state)
    if f.state in rules.RETIRED or f.state == "cleared":
        return
    resolve_action(req, detail_path(f.entry), "customs-entry", f.number)
    request_action(
        req,
        path,
        "filing",
        f.entry.shipment.number + " · 申报交接" + STATES[f.state].split("|")[0],
        "请核实当地要求、授权委托与外部回执。",
        owner=f.editor if f.state == "draft" else None,
        shipment=f.entry.shipment,
        due=f.entry.due,
        urgent=f.state in ("query", "held"),
    )


def begin(board, e, p, d):
    ensure(not e.filings.exclude(state__in=rules.RETIRED).exists(), "本版已有申报交接。")
    v = e.versions.first()
    rules.check(e, p, v)
    f = board.add(
        Filing,
        "FIL",
        author=board.req.member,
        editor=board.req.member,
        profile=p,
        entry=e,
        revision=v,
        evidence=d["evidence"],
    )
    revise(e)
    task(board.req, f)
    record_event(board.req, e, "filing", filing=f.number, profile=p.number)
    return f


def gather(f, extra):
    needed = {r["kind"] for r in f.profile.documents}
    docs = {x["document"].pk: (x["document"], x["purpose"]) for x in extra}
    ensure(len(docs) == len(extra), "请勿重复选择单证。")
    ensure(not needed.difference(doc.kind for doc, _ in docs.values()), "所需随附单证不齐。")
    automatic = {}
    for inv in f.revision.payload["invoices"]:
        automatic[inv["document"]["number"]] = "Commercial invoice · " + inv["reference"]
        for x in inv["items"]:
            for k, label in (("origin_proof", "Origin"), ("permit", "Permit")):
                cert = x[k]
                if cert:
                    automatic[cert["document"]] = label + " · " + cert["number"]
    originals = list(
        Document.objects.filter(shipment=f.entry.shipment, number__in=automatic).defer(
            "data", "text"
        )
    )
    ensure(len(originals) == len(automatic), "申报随附资料有变。")
    for doc in originals:
        docs.setdefault(doc.pk, (doc, automatic[doc.number]))
    return sorted(docs.values(), key=lambda x: x[0].number)


def facts(f, docs):
    records = []
    for doc, purpose in docs:
        ensure(
            doc.shipment_id == f.entry.shipment_id
            and doc.reviewed_by_id
            and not doc.archived_reason,
            "请核对本票原件复核状态。",
        )
        records.append(
            {
                "purpose": purpose,
                **attrs(doc, ("number", "filename", "kind", "mime", "checksum", "version")),
            }
        )
    return records


def complete(board, f, d):
    rules.check(f.entry, f.profile, f.revision)
    local, proposal = normalize(f, d)
    docs = gather(f, d["documents"])
    payload = dict(
        schema="portfold.filing.v1",
        number=f.number,
        entry=f.entry.number,
        revision=f.revision.revision,
        entry_digest=f.revision.digest,
        profile=rules.specification(f.profile),
        profile_digest=f.profile.digest,
        local=local,
        attachments=facts(f, docs),
        correction=d["correction"],
        verification=d["evidence"],
    )
    FilingSource.objects.bulk_create(
        [
            FilingSource(
                workspace=board.ws,
                filing=f,
                document=x,
                file_version=x.version,
                checksum=x.checksum,
                purpose=purpose,
            )
            for x, purpose in docs
        ]
    )
    revise(
        f,
        editor=board.req.member,
        state="review",
        payload=payload,
        digest=canonical_digest(payload),
        proposal=proposal,
    )
    task(board.req, f)


def sources(f):
    return (
        f.sources.select_related("document")
        .defer("document__data", "document__text")
        .order_by("document__number")
    )


def verify(f, *, current=True):
    if current:
        rules.check(f.entry, f.profile, f.revision)
    if not (
        f.digest
        and canonical_digest(f.payload) == f.digest
        and f.payload["entry_digest"] == f.revision.digest == canonical_digest(f.revision.payload)
        and f.payload["profile_digest"] == f.profile.digest == rules.token(f.profile)
        and f.revision.entry_id == f.entry_id
        and f.number == f.payload["number"]
    ):
        raise Conflict("交接、规则或申报版本摘要不符。")
    if current:
        attached = facts(f, [(src.document, src.purpose) for src in sources(f)])
        if attached != f.payload["attachments"]:
            raise Conflict("交接单证已变动，请重新准备。")


def discard(req, f, reason, status="abandoned"):
    revise(f, state=status, change_reason=reason)
    task(req, f)
    revise(f.entry)
    todo(req, f.entry)


def review(board, f, d):
    member = board.req.member
    ensure(member.pk not in (f.editor_id, f.author_id), "交接须由未经办的另一位主管复核。")
    ok = d["decision"] == "accept"
    if ok:
        verify(f)
    revise(
        f,
        reviewer=member,
        decision=d["evidence"],
        reviewed_at=timezone.now(),
        state="approved" if ok else "returned",
    )
    if ok:
        task(board.req, f)
    else:
        discard(board.req, f, d["evidence"], "returned")

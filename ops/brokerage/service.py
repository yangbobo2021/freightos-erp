# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Brokerages coordinate actual agency work without filing declarations on behalf of an authority."""

from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from ..access import next_number, record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..dossiers import service as papers
from ..dossiers.common import chronological
from ..dossiers.models import Dossier
from ..models import Stage
from ..movement import next_step
from ..records import ensure_open
from .guards import SLUG, active, approved, basis, change_locked, documents, gate
from .models import BrokerBundle, BrokerNotice, BrokerRelease

DUTY = "broker-contact"
FOLLOW = {
    "collect": "核实报关行交单",
    "lodged": "跟进报关结果",
    "change": "补交资料并重新核实受理",
    "hold": "核实监管暂停",
    "review": "独立复核放行结果",
    "released": "登记放行节点",
}


def path(c):
    return route(SLUG, c.pk)


def needed(c):
    if c.state == "void":
        return False
    if c.state == "released":
        return c.gate in (Stage.CLEARED, Stage.RELEASED) and next_step(c.shipment) == c.gate
    return (
        c.state not in ("collect", "change")
        or not c.bundles.exclude(dossier__state="complete").exists()
    )


def task(req, c):
    resolve_action(req, path(c), DUTY, "已更新 " + c.number)
    if needed(c):
        request_action(
            req,
            path(c),
            DUTY,
            c.number + " · " + FOLLOW[c.state],
            f"{c.shipment.number} · {c.identity['name']} · {c.country}",
            owner=c.author if c.state not in ("review", "hold") else None,
            shipment=c.shipment,
            due=c.due,
            urgent=c.state in ("review", "hold", "change") or c.due <= timezone.localdate(),
        )


def event(req, c, kind, state, at, evidence, *, reference="", origin="", facts=None, **changes):
    if kind != "appoint":
        revise(c, state=state, last_at=at, **changes)
    notice = BrokerNotice.objects.create(
        workspace=req.workspace,
        case=c,
        actor=req.member,
        at=at,
        kind=kind,
        state=state,
        evidence=evidence,
        reference=reference,
        origin=origin,
        facts=facts or {},
    )
    record_event(req, c, "broker_" + kind, notice=notice.pk, version=c.version, stage=state, at=at)
    task(req, c)


def batch(req, c, at, purpose, medium, existing=None):
    j = c.shipment
    blocking = gate(j, c.side)
    if existing:
        p = existing
        ensure(
            p.shipment_id == j.pk
            and p.gate == blocking
            and p.purpose == "customs"
            and p.direction == "out"
            and p.recipient == c.identity["name"]
            and p.state != "void"
            and not hasattr(p, "broker_bundle"),
            "请使用同票、同接收方、同一限制节点且未被占用的报关资料清单。",
        )
        ensure(not p.history.filter(at__lt=at).exists(), "委托时间晚于既有交单，请核对凭据。")
    else:
        p = Dossier.objects.create(
            workspace=req.workspace,
            number=next_number(req.workspace, "DP"),
            shipment=j,
            recipient=c.identity["name"],
            purpose="customs",
            medium=medium,
            gate=blocking,
            direction="out",
            due=c.due,
            instruction=purpose,
            owner=req.member,
        )
        papers.update(req, p, "collect", purpose)
        record_event(req, p, "new", source=c.number, recipient=p.recipient, gate=blocking)
    BrokerBundle.objects.create(
        workspace=req.workspace, case=c, dossier=p, requested=at, purpose=purpose
    )
    return p


def observe(c, d):
    ensure_open(c.shipment)
    chronological(d["at"], c.last_at)


def invalidate_release(c):
    for r in c.releases.filter(state__in=("review", "released")):
        revise(r, state="invalid")


def document_changed(req, c, text, *, pack=False):
    if c.state == "void":
        return
    invalidate_release(c)
    state = "hold" if c.state == "hold" else "change" if pack or not c.reference else "lodged"
    event(req, c, "invalidate", state, c.last_at, text, receipt={} if pack else c.receipt)


def on_document(req, doc):
    for r in doc.broker_releases.filter(state__in=("review", "released")).select_related(
        "case__shipment"
    ):
        document_changed(req, r.case, "放行凭据变更 · " + doc.number)


def on_pack(req, p):
    bundle = getattr(p, "broker_bundle", None)
    if not bundle or bundle.case.state == "void":
        return
    c = bundle.case
    ensure(p.state != "void", "请先在报关委托核实撤销依据，退补材料可在原交单重整。")
    if p.state == "change":
        document_changed(req, c, "交单资料变更 · " + p.number, pack=True)
    else:
        revise(c)
        task(req, c)


def on_job(req, job):
    from .guards import description

    for c in active(job):
        c.shipment = job
        now = description(job)
        # A change to fields actually sent makes the corresponding pack obsolete.
        # A reference-only change requires reconciling the filing with the broker.
        affected = []
        for b in c.bundles.select_related("dossier").exclude(
            dossier__state__in=("collect", "change")
        ):
            p = b.dossier
            h = p.history.first()
            if h and h.snapshot["contents"]["shipment"] != now["shipment"]:
                affected.append(p)
        if affected:
            for p in affected:
                papers.invalidate(req, p, "本票交单信息已变化 · " + job.number)
        elif c.receipt and any(c.receipt["documents"].get(k) != v for k, v in now.items()):
            document_changed(req, c, "报关所据货物或运输信息变更 · " + job.number, pack=True)


def lodge(board, c, d):
    observe(c, d)
    raw = documents(c, d["at"])
    ref = d["reference"]
    ensure(
        not active(c.shipment)
        .filter(reference__iexact=ref, country=c.country, side=c.side)
        .exclude(pk=c.pk)
        .exists(),
        "本票该地区已有相同受理号。",
    )
    receipt = dict(
        documents=raw,
        at=d["at"].isoformat(),
        reference=ref,
        origin=d["origin"],
        evidence=d["evidence"],
    )
    c.reference = ref
    event(
        board.req,
        c,
        "lodge",
        "lodged",
        d["at"],
        d["evidence"],
        reference=ref,
        origin=d["origin"],
        receipt=receipt,
        facts=receipt,
    )


def ask(board, c, d):
    observe(c, d)
    ensure(d["due"] >= timezone.localdate(d["at"]), "补件期限早于要求时刻。")
    invalidate_release(c)
    c.due = d["due"]
    p = batch(board.req, c, d["at"], d["evidence"], d["medium"])
    event(
        board.req,
        c,
        "ask",
        "hold" if c.restrictions else "change",
        d["at"],
        d["evidence"],
        origin=d["origin"],
        receipt={},
        facts=dict(number=p.number, deadline=str(c.due)),
    )


def hold(board, c, d):
    observe(c, d)
    invalidate_release(c)
    event(
        board.req,
        c,
        "hold",
        "hold",
        d["at"],
        d["evidence"],
        origin=d["origin"],
        restrictions=d["evidence"],
    )


def resume(board, c, d):
    observe(c, d)
    event(
        board.req,
        c,
        "resume",
        "lodged" if c.receipt else "change",
        d["at"],
        d["evidence"],
        origin=d["origin"],
        restrictions="",
    )


def register_release(board, c, d):
    observe(c, d)
    facts = basis(c, d["at"], d["original"])
    r = board.add(
        BrokerRelease, case=c, revision=c.revision + 1, author=board.req.member, basis=facts, **d
    )
    event(
        board.req,
        c,
        "release",
        "review",
        d["at"],
        d["evidence"],
        reference=d["reference"],
        origin=d["authority"],
        revision=r.revision,
        facts=dict(revision=r.revision),
    )


def review(board, c, d):
    ensure_open(c.shipment)
    r = c.releases.get(revision=c.revision)
    ensure(r.state == "review", "请重新核实当前待审放行记录。")
    if r.author_id == board.req.member.pk:
        raise PermissionDenied("请由另一位关务或负责人核实。")
    approve = d["decision"] == "approve"
    if approve:
        ensure(basis(c, r.at, r.original) == r.basis, "交单或放行原件已有变更，请退回。")
    revise(
        r,
        state="released" if approve else "rejected",
        reviewer=board.req.member,
        checked=timezone.now(),
        answer=d["evidence"],
    )
    event(
        board.req,
        c,
        d["decision"],
        "released" if approve else "lodged",
        r.at,
        d["evidence"],
        reference=r.reference,
        facts=dict(revision=r.revision),
    )


def withdraw(board, c, d):
    observe(c, d)
    ensure(
        not change_locked(c) and not c.restrictions,
        "已完成适用交接或监管暂停中，请先核对处置依据。",
    )
    invalidate_release(c)
    event(board.req, c, "void", "void", d["at"], d["evidence"], origin=d["origin"])


def apply(board, c, d):
    from ..transport import record_stage

    j = c.shipment
    ensure(
        next_step(j) == c.gate and c.gate in (Stage.CLEARED, Stage.RELEASED),
        "请按单票适用节点办理。",
    )
    rows = active(j).filter(gate=c.gate).order_by("pk")
    refs = []
    for case in rows:
        decision = approved(case, d["day"])
        refs.append(f"{case.number} {decision.reference}")
    proof = " · ".join([d["evidence"], *refs])
    if len(proof) > 400:
        proof = d["evidence"] + " · " + c.number + " + " + str(len(refs) - 1)
    m = record_stage(board.req, j, c.gate, d["day"], proof)
    event(
        board.req,
        c,
        "post",
        "released",
        c.last_at,
        d["evidence"],
        facts=dict(milestone=m.pk, references=refs),
    )


def milestone(req, job):
    for c in active(job).filter(state="released"):
        c.shipment = job
        task(req, c)

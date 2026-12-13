# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone
from rest_framework.exceptions import APIException, PermissionDenied

from ..access import LEADS, Conflict, record_event, revise
from ..boards.duties import request_action, resolve_action
from ..boards.freight import canonical_digest, ensure
from ..dossiers.common import chronological
from ..models import Stage
from ..records import ensure_open
from . import plans
from .attachments import checked_address, read_file
from .common import LIVE, latest, path
from .content import context, outward, render
from .models import DispatchEdition, DispatchLog, DispatchNotice

DUTY = "dispatch-evidence"
FOLLOW = {
    "review": "独立复核对外通知",
    "change": "核对依据并重拟通知",
    "ready": "核对通知交付凭证",
    "sent": "跟进收件回执",
}


def log(req, n, v, action, evidence, at=None):
    actor = getattr(req, "member", None)
    stamp = at or timezone.now()
    e = DispatchLog.objects.create(
        workspace_id=n.workspace_id,
        edition=v,
        actor=actor,
        visitor=getattr(req, "portal", None),
        kind=action,
        explanation=evidence,
        at=stamp,
    )
    record_event(
        req,
        n,
        "dispatch_" + action,
        event=e.pk,
        revision=v.revision,
        at=stamp,
        state=n.state,
        digest=v.digest,
        client=e.visitor_id,
    )
    resolve_action(req, path(n), DUTY, "已更新 " + n.number)
    if n.state in FOLLOW:
        request_action(
            req,
            path(n),
            DUTY,
            n.number + " · " + FOLLOW[n.state],
            n.shipment.number + " · " + v.basis["recipient"]["name"],
            owner=n.owner if n.state != "review" else None,
            shipment=n.shipment,
            due=n.due,
            urgent=n.due <= timezone.localdate() or n.state == "change",
        )


def checksum(data, subject, body):
    return canonical_digest(data, subject, body)


def prepare(board, n, d):
    req = board.req
    j, party, site, pack, basis, advice = plans.read(board, n, d)
    ensure(d["due"] >= timezone.localdate(), "跟进期限不得早于今天。")
    creating = n is None
    if creating:
        n = board.add(
            DispatchNotice,
            "NT",
            shipment=j,
            recipient=party,
            audience=basis["recipient"]["audience"],
            topic=basis["topic"],
            due=d["due"],
            owner=req.member,
        )
    else:
        prev = latest(n)
        revise(prev, state="superseded")
        revise(
            n, revision=n.revision + 1, due=d["due"], owner=req.member, state="review", reference=""
        )
    subject, body = render(basis, advice["lang"], d["addition"], d["reply"])
    v = board.add(
        DispatchEdition,
        notice=n,
        site=site,
        pack=pack,
        source_id=basis["source"]["id"] if basis["source"] else None,
        author=req.member,
        revision=n.revision,
        authority=d["authority"],
        lang=advice["lang"],
        basis=basis,
        suggestion=advice,
        due=n.due,
        response_required=d["reply"],
        subject=subject,
        text=body,
        addition=d["addition"],
        digest=checksum(basis, subject, body),
    )
    log(req, n, v, "create" if creating else "redraft", v.authority)
    return n


def consistent(n, v, *, contents=False):
    ctx = context(n.shipment, n.recipient, n.audience, v.site, v.pack)
    data = outward(n.shipment, ctx, n.topic)
    subject, body = render(data, v.lang, v.addition, v.response_required)
    if not (
        n.state == v.state
        and v.revision == n.revision
        and data == v.basis
        and subject == v.subject
        and body == v.text
        and v.digest == checksum(data, subject, body)
    ):
        raise Conflict("业务、附件或收件信息变化，请重新拟稿。")
    if contents and data["pack"]:
        for attachment in data["pack"]["files"]:
            read_file(n.shipment, attachment)


def current(n, v):
    if n.state not in ("review", "ready"):
        return False
    try:
        consistent(n, v)
    except APIException:
        return False
    return True


def verified(n, v):
    ensure(
        n.state == "ready" and v.reviewer_id and v.reviewer_id != v.author_id and v.reviewed_at,
        "通知尚未独立复核。",
    )
    consistent(n, v)


def review(board, n, d):
    v = latest(n)
    if v.author_id == board.req.member.pk:
        raise PermissionDenied("请交由另一位经办人或主管复核。")
    yes = d["decision"] == "approve"
    if yes:
        consistent(n, v, contents=True)
    state = "ready" if yes else "change"
    revise(
        v, reviewer=board.req.member, reviewed_at=timezone.now(), verdict=d["evidence"], state=state
    )
    revise(n, state=state)
    log(board.req, n, v, d["decision"], v.verdict)


def mark_sent(req, n, v, *, channel, at, reference, evidence, portal=None):
    verified(n, v)
    chronological(at, v.reviewed_at.replace(second=0, microsecond=0))
    if channel == "email":
        ensure(checked_address(v.basis["recipient"]["email"]), "请核对审核时的有效邮件地址。")
    ensure(
        not DispatchEdition.objects.filter(
            workspace_id=n.workspace_id, channel=channel, reference__iexact=reference
        ).exists(),
        "该渠道已记录相同的发送凭据。",
    )
    for f in (v.basis["pack"] or {}).get("files", []):
        read_file(n.shipment, f)
    state = "sent" if v.response_required else "complete"
    revise(
        v,
        sent_at=at,
        channel=channel,
        reference=reference,
        proof=evidence,
        sender=req.member,
        portal=portal,
        state=state,
    )
    revise(n, reference=reference, state=state)
    if v.pack_id:
        from ..dossiers.packets import Packets

        Packets(req).send(v.pack, dict(at=at, tracking=reference, evidence=evidence))
        record_event(req, v.pack, "send", source=n.number, revision=v.revision, reference=reference)
    log(req, n, v, "send", evidence, at)


def send(board, n, d):
    v = latest(n)
    t = v.source
    if d.pop("finish"):
        ensure(
            n.audience == "customer"
            and n.topic == "change"
            and t
            and t.source.startswith("sailing-")
            and not t.managed
            and not t.completed_at
            and t.shipment_id == n.shipment_id,
            "只有当前客户的班期通知可同步完成相应单票任务。",
        )
        if t.team_id and t.owner_id != board.req.member.pk and board.req.member.role not in LEADS:
            raise PermissionDenied("班期任务须由本组经办或主管办理。")
        finish = True
    else:
        finish = False
    mark_sent(board.req, n, v, **d)
    if finish:
        revise(t, completed_at=timezone.now(), resolution=n.number + " · " + v.reference)
        record_event(board.req, t, "complete", resolution=t.resolution, source=n.number)


def receive(req, n, v, kind, at, evidence):
    ensure(
        n.state in ("complete", "sent") and not v.outcome and v.sent_at,
        "本通知尚未交付或已有答复。",
    )
    chronological(at, v.sent_at)
    if kind == "confirm":
        state = "confirmed"
    else:
        ensure_open(n.shipment)
        ensure(
            not DispatchNotice.objects.filter(
                shipment=n.shipment,
                recipient=n.recipient,
                audience=n.audience,
                topic=n.topic,
                state__in=LIVE,
            )
            .exclude(pk=n.pk)
            .exists(),
            "已有更新通知，请在最新版本继续跟进。",
        )
        state = "change"
    revise(v, outcome=kind, outcome_at=at, reply=evidence, state=state)
    revise(n, state=state)
    log(req, n, v, kind, evidence, at)


def withdraw(board, n, d):
    v = latest(n)
    revise(v, state="void")
    revise(n, state="void")
    log(board.req, n, v, "void", d["evidence"])


def guard(job, stage):
    if stage in (Stage.CANCELLED, Stage.CLOSED):
        ensure(
            not job.dispatch_notices.filter(state__in=LIVE).exists(),
            "请先核对未完成的客户或代理通知。",
        )


def protect(job, attrs):
    if "customer" in attrs and job.customer_id != attrs["customer"].pk:
        ensure(
            not job.dispatch_notices.exclude(state="void").exists()
            and not job.dispatch_notices.filter(editions__sent_at__isnull=False).exists(),
            "此票已有关联通知，请保留原委托人。",
        )


def refresh(req, rows):
    for n in (
        rows.filter(state__in=("review", "ready"))
        .select_related("recipient", "shipment__consol", "owner")
        .distinct()
    ):
        v = latest(n)
        if not current(n, v):
            revise(v, state="change")
            revise(n, state="change")
            log(req, n, v, "revoke", "内容依据已变化 · Evidence changed")


def pack_changed(req, pack):
    if pack.state != "ready":
        refresh(
            req,
            DispatchNotice.objects.filter(
                editions__pack=pack, editions__state__in=("review", "ready")
            ),
        )


def job_changed(req, j):
    refresh(req, j.dispatch_notices.all())

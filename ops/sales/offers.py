# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Handed-out prices, documented replies and the follow-up still owed."""

from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..access import SALES, Conflict, record_event, revise, scoped
from ..contracts import space
from ..correspondence import require_current
from ..models import Membership, Quote
from . import presentation, service
from .models import QuoteContact, QuoteRelease

CHANNELS = ("email", "meeting", "call", "message", "client_system", "edi")
OPEN = ("issued", "received")
DECIDED = ("accepted", "declined", "change")


class Contact(serializers.Serializer):
    channel = serializers.ChoiceField(choices=CHANNELS)
    evidence = serializers.CharField(max_length=300)
    event_on = serializers.DateField()
    follow_on = serializers.DateField(required=False, allow_null=True)
    owner = serializers.IntegerField(required=False, min_value=1, max_value=2**63 - 1)


class Issue(Contact):
    recipient = serializers.CharField(max_length=240)
    digest = serializers.CharField(max_length=64)


class Publish(Issue):
    channel = serializers.ChoiceField(choices=["portal"])


class Reply(Contact):
    kind = serializers.ChoiceField(choices=(*DECIDED, "follow", "received"))


def checked(req, q, release=None, *, portal=None):
    if q.state != "approved":
        raise ValidationError("请选择有效的已批报价。")
    if portal:
        form = Publish(
            data={
                **req.data,
                "recipient": portal.contact + " · " + portal.username,
                "channel": "portal",
                "event_on": timezone.localdate(),
            }
        )
    else:
        form = (Reply if release else Issue)(data=req.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    when = data["event_on"]
    after = release.last_on if release else timezone.localdate(q.approved_at)
    today = timezone.localdate()
    if when < after or when > today:
        raise ValidationError("日期不能早于上次记录或晚于今天。")
    kind = data.get("kind")
    if kind not in ("declined", "change") and today > q.valid_until:
        raise ValidationError("报价已到期，请重新核价。")
    if kind not in DECIDED:
        if not data.get("follow_on") or not today <= data["follow_on"] <= q.valid_until:
            raise ValidationError("跟进日期应在今天至报价截止日之间。")
        owner = (
            scoped(req, Membership, data["owner"])
            if data.get("owner")
            else (release.owner if release else req.member)
        )
        if not service.rep_ok(owner):
            raise ValidationError("请选择有效的销售或定价负责人。")
        data["owner"] = owner
    elif data.get("follow_on") or data.get("owner"):
        raise ValidationError("客户已有结论，无需设置下一步跟进日。")
    return data


def describe(q):
    release = getattr(q, "publication", None)
    previous = q.predecessor
    following = getattr(q, "successor", None)
    live = q.state == "approved" and not q.source_changed

    def brief(other):
        return dict(id=other.pk, number=other.number, state=other.state) if other else None

    summary = dict(
        previous=brief(previous),
        replacement=brief(following),
        risks=presentation.readiness(q) if q.state in ("draft", "approved") else [],
        digest=presentation.checksum(presentation.projection(q)) if live else None,
        source_version=q.enquiry.version if q.enquiry_id else None,
    )
    if not release:
        return summary
    events = [
        dict(
            id=act.pk,
            actor=act.actor_id,
            client=act.portal.contact if act.portal_id else "",
            kind=act.kind,
            channel=act.channel,
            on=act.event_on,
            logged_at=act.created_at,
            evidence=act.evidence,
            follow_on=act.next_on,
        )
        for act in release.timeline.select_related("portal")
    ]
    summary["release"] = dict(
        id=release.pk,
        hidden_at=release.hidden_at,
        booking=release.orders.filter(state__in=("submitted", "change", "opened"))
        .values("id", "number", "state")
        .first(),
        owner=release.owner_id,
        sent_by=release.issued_by_id,
        issued_on=release.issued_on,
        recipient=release.recipient,
        channel=release.channel,
        digest=release.digest,
        version=release.version_sent,
        status=release.status,
        last_on=release.last_on,
        follow_on=release.follow_on,
        replied_on=release.replied_on,
        closed_reason=release.closed_reason,
        abandoned_at=release.abandoned_at,
        events=events,
    )
    return summary


def record(req, q, release, kind, data):
    event = QuoteContact.objects.create(
        workspace=req.workspace,
        release=release,
        kind=kind,
        actor=getattr(req, "member", None),
        portal=getattr(req, "portal", None),
        event_on=data["event_on"],
        evidence=data["evidence"],
        channel=data["channel"],
        next_on=release.follow_on,
    )
    record_event(
        req,
        q,
        "quote_" + kind,
        event=event.pk,
        evidence=event.evidence,
        channel=event.channel,
        date=event.event_on,
        copy=release.digest,
        owner=release.owner_id,
        next_on=release.follow_on,
    )


def issue(req, q, *, portal=None):
    if hasattr(q, "publication"):
        raise Conflict("已登记该版本的报价，请通过跟进记录后续沟通。")
    data = checked(req, q, portal=portal)
    presentation.current(q)
    space.confirm(q)
    terms = presentation.projection(q)
    digest = presentation.checksum(terms)
    if data["digest"] != digest:
        raise Conflict("请重新核对本次对外报价内容。")
    result = QuoteRelease.objects.create(
        workspace=req.workspace,
        quote=q,
        owner=data["owner"],
        issued_by=req.member,
        portal=portal,
        issued_on=data["event_on"],
        recipient=data["recipient"],
        channel=data["channel"],
        version_sent=q.version,
        presentation=terms,
        digest=digest,
        follow_on=data["follow_on"],
        last_on=data["event_on"],
    )
    revise(q)
    if q.enquiry_id and (case := getattr(q.enquiry, "rfq", None)):
        # The issued offer now carries its own next contact. Keep prior notes as history.
        changes = {}
        if not case.owner_id and not getattr(q.enquiry, "opportunity", None):
            changes["owner"] = result.owner
        if case.next_at:
            changes.update(next_step="", next_at=None, waiting_edition=None)
        if changes:
            revise(case, **changes)
    record(req, q, result, "issued", data)
    service.changed(req, q, "issued")


def change(req, q, r, data, notify=True):
    kind = data["kind"]
    final = kind in DECIDED
    stopped = kind in ("change", "declined")
    revise(
        r,
        status=r.status if kind == "follow" else kind,
        last_on=data["event_on"],
        replied_on=data["event_on"] if final else None,
        closed_reason=data["evidence"] if stopped else "",
        owner=data.get("owner", r.owner),
        follow_on=None if final else data["follow_on"],
    )
    record(req, q, r, kind, data)
    if notify:
        revise(q, state="void" if stopped else "approved")
        if stopped:
            record_event(req, q, "void", reason=data["evidence"], decision=kind)
        service.changed(req, q, "client_" + kind)
        if (
            stopped
            and q.enquiry_id
            and q.enquiry.state == "quoted"
            and not q.enquiry.quotes.exclude(state="void").exists()
        ):
            revise(q.enquiry, state="reviewed")
            record_event(req, q.enquiry, "reopen", quote=q.number, reason=data["evidence"])


def reply(req, q):
    r = getattr(q, "publication", None)
    if not r or r.status not in OPEN:
        raise ValidationError("请选择已登记出具且尚无最终答复的报价。")
    data = checked(req, q, r)
    kind = data["kind"]
    if kind not in ("change", "declined"):
        require_current(q)
    if kind == "received" and r.status == "received":
        raise ValidationError("已登记收到，请补充跟进或最终答复。")
    change(req, q, r, data)


def check_source(form, attrs):
    previous = form.initial_data.get("revision_of")
    if previous is None:
        return
    if form.instance:
        raise ValidationError("不可更改改价来源。")
    req = form.context["request"]
    q = scoped(req, Quote, previous)
    service.stale(form.initial_data, "revision_version", q)
    r = getattr(q, "publication", None)
    if (
        not r
        or r.status != "change"
        or r.abandoned_at
        or q.state != "void"
        or hasattr(q, "successor")
    ):
        raise Conflict("请选择尚未改报的客户改价请求。")
    if q.customer_id != attrs["customer"].pk or q.enquiry_id != getattr(
        attrs.get("enquiry"), "pk", None
    ):
        raise ValidationError("改报须与原报价的客户和来源一致。")
    attrs["predecessor"] = q


def connect(req, q):
    if not (old := q.predecessor):
        return
    before = service.related(old)
    after = service.related(q)
    if before and before != after:
        raise ValidationError("请沿用原销售机会重新报价。")
    revise(old)
    record_event(req, old, "replaced", replacement=q.number)
    record_event(req, q, "replacement", previous=old.number)


def conversion(req, q, evidence):
    r = getattr(q, "publication", None)
    if r and r.status in OPEN:
        change(
            req,
            q,
            r,
            dict(
                kind="accepted",
                channel="conversion",
                event_on=timezone.localdate(),
                evidence=evidence,
            ),
            notify=False,
        )


def replacement_candidate(mail):
    records = list(
        Quote.objects.filter(
            enquiry=mail,
            state="void",
            publication__status="change",
            publication__abandoned_at=None,
            successor__isnull=True,
        ).values_list("id", "version")[:2]
    )
    if len(records) == 1:
        return dict(revision_of=records[0][0], revision_version=records[0][1])
    return {}


def close(req, q, reason):
    r = getattr(q, "publication", None)
    if (
        q.state != "void"
        or not r
        or r.status != "change"
        or r.abandoned_at
        or hasattr(q, "successor")
    ):
        raise Conflict("没有待处理的改报请求。")
    revise(r, abandoned_at=timezone.now())
    revise(q)
    record(
        req,
        q,
        r,
        "closed",
        dict(event_on=timezone.localdate(), channel="internal", evidence=reason),
    )


def followups(ctx):
    if ctx.role not in SALES:
        return
    rows = (
        QuoteRelease.objects.filter(workspace=ctx.ws)
        .filter(monitoring())
        .select_related("quote", "owner__user", "quote__enquiry", "quote__offer__opportunity")
        .defer("quote__enquiry__original", "quote__enquiry__body", "presentation")
    )
    for r in rows.iterator(chunk_size=300):
        q = r.quote
        if q.source_changed and q.state != "void":
            continue
        expired = q.valid_until < ctx.today
        if r.status == "change" and (opp := service.related(q)) and opp.phase in ("won", "lost"):
            continue
        if r.status == "change" and q.enquiry_id and q.enquiry.state in ("archived", "won"):
            continue
        if r.status == "change":
            label = "客户要求改价|Customer requested revision"
            why = "原报价已作废，需决定是否重新报价。|The prior offer was withdrawn. Check whether to reprice."
            step = "核对要求，重新报价或登记不再跟进。|Review the request, reprice or close the request."
            due = r.replied_on
        elif expired:
            label = "已出具报价到期|Issued quote expired"
            why = "报价有效期已过，不能成交。|The validity period has ended."
            step = "复核客户意向，改报或终止。|Check customer intent and reprice or withdraw."
            due = q.valid_until
        elif r.status == "accepted":
            label = "客户接受待转单|Acceptance to convert"
            why = "客户已同意，尚未生成单票。|The customer agreed but no shipment has been opened."
            step = "核对客户确认、时效和舱位后转单。|Verify consent, timing and capacity before conversion."
            due = r.replied_on
        else:
            label = "跟进客户报价|Follow up on quote"
            why = "已出具，尚待客户明确答复。|Sent. A customer decision is outstanding."
            step = "核实客户答复及下一次跟进。|Review the reply and plan the next contact."
            due = r.follow_on
        owner = r.owner_id if service.rep_ok(r.owner) else None
        yield ctx.signal(
            q,
            "quote_follow",
            "sales",
            label,
            f"/quotes/{q.pk}",
            why,
            step,
            priority=1 if not owner or due <= ctx.today else 2,
            due=due,
            owner=owner,
            refs=[q.origin + " → " + q.destination],
            customer=q.customer_snapshot.get("name", ""),
        )


def monitoring():
    from django.db.models import Q

    return Q(quote__state="approved", status__in=(*OPEN, "accepted")) | Q(
        quote__state="void", status="change", quote__successor=None, abandoned_at=None
    )

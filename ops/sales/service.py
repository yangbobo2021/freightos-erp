# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A transport requirement can have many alternatives but exactly one commercial result."""

from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from .. import pricing
from ..access import LEADS, SALES, Conflict, record_event, require, revise, scoped
from ..contracts.models import TariffRevision
from ..correspondence import require_current
from ..localization import message as localized
from ..models import Quote
from ..records import text_input
from .models import LOST, OPEN, Offer, Opportunity, SalesEvent


def rep_ok(person):
    return person.active and person.user.is_active and person.role in SALES


def stale(data, key, obj):
    if str(data.get(key)) != str(obj.version):
        raise Conflict("关联记录已更新，请重新核对。")


def active(item):
    if item.phase not in OPEN:
        raise ValidationError("机会已结束。")


def snapshot(item):
    return dict(
        phase=item.phase,
        version=item.version,
        owner=item.owner_id,
        commitment=item.commitment,
        next_step=item.next_step,
        next_on=str(item.next_on),
        requirement=item.requirement,
        mode=item.mode,
        target_on=str(item.target_on) if item.target_on else None,
    )


def log(req, item, kind, evidence, before=None, **facts):
    e = SalesEvent.objects.create(
        workspace=req.workspace,
        actor=getattr(req, "member", None),
        portal=getattr(req, "portal", None),
        opportunity=item,
        kind=kind,
        evidence=evidence,
        before=before or {},
        after=snapshot(item),
        facts=facts,
    )
    record_event(
        req, item, "opportunity_" + kind, event=e.pk, phase=item.phase, version=item.version
    )


def offers(item):
    return (
        Quote.objects.filter(workspace=item.workspace, offer__opportunity=item)
        .select_related("enquiry")
        .defer("enquiry__original", "enquiry__body")
        .order_by("pk")
    )


def unresolved(item):
    return offers(item).exclude(state__in=["void", "won"])


def summary(q):
    return dict(
        id=q.pk,
        number=q.number,
        version=q.version,
        carrier=q.carrier,
        origin=q.origin,
        destination=q.destination,
        mode=q.mode,
        direction=q.direction,
        category=q.category,
        equipment=q.equipment,
        quantity=q.quantity,
        valid_until=str(q.valid_until),
        source_changed=q.source_changed,
        state=q.state,
        totals=pricing.totals(q),
    )


def compatible(item, q):
    active(item)
    require_current(q)
    if (
        q.customer_id != item.customer_id
        or q.workspace_id != item.workspace_id
        or q.enquiry_id != item.enquiry_id
    ):
        raise ValidationError("报价客户或来源委托与机会不符。")
    if q.state in ("won", "void"):
        raise ValidationError("不能关联已终结的报价。")


def connect(req, item, q):
    compatible(item, q)
    if Offer.objects.filter(quote=q).exists():
        raise Conflict("此报价已属于另一项机会。")
    Offer.objects.create(workspace=req.workspace, opportunity=item, linked_by=req.member, quote=q)
    record_event(req, q, "offer", opportunity=item.number)


def start(req, item):
    existing = []
    if item.enquiry_id:
        for q in item.enquiry.quotes.exclude(state="void").order_by("pk"):
            connect(req, item, q)
            existing.append(summary(q))
        if existing:
            item.phase = "offered"
            item.save(update_fields=["phase"])
    log(req, item, "open", item.source, offers=existing, customer=item.customer.name)


def on_quote_create(req, q, data):
    item = None
    if data.get("opportunity") is not None:
        item = scoped(req, Opportunity, data["opportunity"])
        stale(data, "opportunity_version", item)
    elif q.enquiry_id:
        item = Opportunity.objects.filter(workspace=req.workspace, enquiry_id=q.enquiry_id).first()
    if not item:
        return
    connect(req, item, q)
    changed(req, q, "offer", item)


def related(q):
    ref = getattr(q, "offer", None)
    return ref.opportunity if ref else None


def changed(req, q, kind, item=None):
    item = item or related(q)
    if not item:
        return
    active(item)
    old = snapshot(item)
    revise(item, phase="offered" if unresolved(item).exists() else "qualified")
    log(req, item, kind, q.number, old, quote=summary(q))


def link_quote(req, item):
    active(item)
    q = scoped(req, Quote, req.data.get("quote"))
    stale(req.data, "quote_version", q)
    connect(req, item, q)
    changed(req, q, "offer", item)


def supplement(req, mail, reply):
    item = getattr(mail, "opportunity", None)
    if item and item.phase in OPEN:
        before = snapshot(item)
        revise(item)
        log(
            req, item, "supplement", reply.evidence, before, edition=reply.edition, mail=mail.number
        )


def protect_mail(mail, customer=None, archive=False):
    if mail.portal_id and not archive and mail.customer_id != getattr(customer, "pk", None):
        raise ValidationError("门户询价须保留提交客户。")
    item = getattr(mail, "opportunity", None)
    if not item:
        return
    if archive and item.phase in OPEN:
        raise ValidationError("此委托尚有跟进中的销售机会。")
    if not archive and item.customer_id != getattr(customer, "pk", None):
        raise ValidationError("委托与销售机会的客户不符。")


def activity(req, item, data, *, accepted=False):
    kind = data.pop("kind")
    evidence = data.pop("evidence")
    before = snapshot(item)
    if kind == "reopen":
        require(req, LEADS)
        if item.phase != "lost" or item.enquiry_id and item.enquiry.state in ("won", "archived"):
            raise ValidationError("仅能重开来源仍有效的流失机会。")
        data.update(phase="qualified", outcome={}, closed_at=None)
    else:
        active(item)
        if kind == "qualify":
            if item.phase != "lead":
                raise ValidationError("该机会已核实需求或已报价。")
            data["phase"] = "qualified"
    if not item.customer.active:
        raise ValidationError("请先核对客户是否仍有效。")
    if not rep_ok(data.get("owner", item.owner)):
        raise ValidationError("请指定有效的销售负责人。")
    taking = accepted and kind == "handover" and data.get("owner") == req.member
    if (
        "owner" in data
        and item.owner_id != data["owner"].pk
        and req.member.pk != item.owner_id
        and not taking
    ):
        require(req, LEADS)
    revise(item, **data)
    log(req, item, kind, evidence, before)


def check_order(q):
    from ..portal.models import FreightRequest
    from ..portal.reservations import OPEN as pending

    if FreightRequest.objects.filter(release__quote=q, state__in=pending).exists():
        raise Conflict(localized("报价 {0} 已关联待处理的订舱委托，请先核实客户要求。", q.number))


def close_alternatives(req, item, reason, winner=None):
    alternatives = unresolved(item)
    if winner:
        alternatives = alternatives.exclude(pk=winner.pk)
    ended = []
    for q in alternatives:
        check_order(q)
        ended.append(summary(q))
        revise(q, state="void")
        record_event(req, q, "void", reason=reason, opportunity=item.number)
    return ended


def validate_conversion(req, q):
    item = related(q)
    if item:
        compatible(item, q)
        stale(req.data, "opportunity_version", item)
    return item


def conversion(req, item, q, job, evidence):
    if not item:
        return
    before = snapshot(item)
    ended = close_alternatives(req, item, "客户已确认同一需求的其他报价", q)
    outcome = dict(
        kind="shipment",
        number=job.number,
        id=job.pk,
        quote=summary(q),
        commitment=item.commitment,
        evidence=evidence,
    )
    revise(item, phase="won", shipment=job, closed_at=timezone.now(), outcome=outcome)
    log(req, item, "convert", evidence, before, outcome=outcome, ended=ended)
    record_event(req, job, "commercial_handover", opportunity=item.number)


def acknowledge(req, item):
    # The opportunity version protects the conversation. Also compare the visible quote set.
    expected = [dict(id=i, version=v) for i, v in unresolved(item).values_list("pk", "version")]
    if req.data.get("alternatives") != expected:
        raise Conflict("待结束的报价与核对清单不一致，请重新确认。")


def loss(req, item):
    active(item)
    acknowledge(req, item)
    evidence = text_input(req, "evidence", 600)
    reason = serializers.ChoiceField(choices=LOST).run_validation(req.data.get("reason"))
    old = snapshot(item)
    ended = close_alternatives(req, item, "本次需求已流失")
    if item.enquiry_id and item.enquiry.state == "quoted":
        revise(item.enquiry, state="reviewed")
        record_event(req, item.enquiry, "lost", opportunity=item.number)
    outcome = dict(kind="lost", evidence=evidence, reason=reason)
    revise(item, phase="lost", outcome=outcome, closed_at=timezone.now())
    log(req, item, "lost", evidence, old, outcome=outcome, ended=ended)


def agreements(item):
    day = timezone.localdate()
    query = TariffRevision.objects.filter(
        workspace=item.workspace,
        quota__customer=item.customer,
        quota__customer__active=True,
        quota__state="active",
        quota__pool__state="active",
        quota__pool__end__gte=day,
        state="active",
        rate__active=True,
        rate__valid_until__gte=day,
        rate__valid_from__lte=day,
        opportunity__isnull=True,
    ).select_related("quota__pool", "rate")
    if item.mode:
        query = query.filter(rate__mode=item.mode)
    if item.target_on and item.target_on >= day:
        query = query.filter(
            rate__valid_until__gte=item.target_on,
            quota__pool__start__lte=item.target_on,
            quota__pool__end__gte=item.target_on,
        )
    return query.order_by("-pk")


def terms(v):
    return dict(
        id=v.pk,
        version=v.version,
        number=v.quota.number,
        revision=v.seq,
        quota=v.quota_id,
        quota_version=v.quota.version,
        terms=v.quota.terms,
        rate=v.rate_id,
        rate_version=v.rate.version,
        carrier=v.rate.carrier,
        origin=v.rate.origin,
        destination=v.rate.destination,
        mode=v.rate.mode,
        category=v.rate.category,
        valid_until=str(v.rate.valid_until),
    )


def sign(req, item):
    active(item)
    if item.enquiry_id and not item.enquiry.reviewed_by_id:
        raise ValidationError("请先核对最新补件。")
    acknowledge(req, item)
    if item.phase == "lead":
        raise ValidationError("请先核实运输需求。")
    evidence = text_input(req, "evidence", 600)
    v = scoped(req, TariffRevision, req.data.get("contract"))
    match = agreements(item).filter(pk=v.pk).first()
    if not match:
        raise Conflict("客户专属协议已变更、已关联或与需求不符。")
    for k, o in [
        ("contract_version", match),
        ("quota_version", match.quota),
        ("rate_version", match.rate),
    ]:
        stale(req.data, k, o)
    old = snapshot(item)
    ended = close_alternatives(req, item, "客户已签约长期协议")
    outcome = dict(
        kind="contract", evidence=evidence, commitment=item.commitment, contract=terms(match)
    )
    revise(item, phase="won", contract=match, closed_at=timezone.now(), outcome=outcome)
    if item.enquiry_id:
        revise(item.enquiry, state="won")
        record_event(req, item.enquiry, "contract", opportunity=item.number, contract=match.pk)
    log(req, item, "sign", evidence, old, outcome=outcome, ended=ended)


def orphaned():
    return Q(owner__active=False) | Q(owner__user__is_active=False) | ~Q(owner__role__in=SALES)


def opportunities(ctx):
    if ctx.role not in SALES:
        return
    rows = Opportunity.objects.filter(workspace=ctx.ws, phase__in=OPEN).select_related(
        "owner__user", "customer"
    )
    for item in rows.iterator(chunk_size=250):
        assigned = rep_ok(item.owner)
        if not assigned and ctx.role not in LEADS:
            continue
        yield ctx.signal(
            item,
            "opportunity",
            "sales",
            "销售跟进|Opportunity follow-up" if assigned else "转派机会|Reassign opportunity",
            f"/pipeline/{item.pk}",
            "已约定下次跟进时间。|A next contact date is on file."
            if assigned
            else "当前负责人无法继续跟进。|The assigned seller is no longer eligible.",
            "核对需求、报价和客户反馈。|Review requirements, offers and customer feedback."
            if assigned
            else "指定可继续跟进的同事。|Assign an eligible colleague.",
            priority=0
            if not assigned or item.next_on < ctx.today
            else 1
            if item.next_on == ctx.today
            else 2,
            due=item.next_on,
            owner=item.owner_id if assigned else None,
            review=not assigned,
            title=item.next_step if assigned else item.title,
            refs=[item.customer.name],
        )

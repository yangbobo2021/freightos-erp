# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Explicit proposals, acknowledgments and holds. Never perform an underlying approval."""

from dataclasses import asdict
from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.exceptions import PermissionDenied, ValidationError

from ..access import LEADS, Conflict, check_version, record_event, require, revise
from ..foundation.fingerprints import digest
from ..foundation.tracking import active_write
from .catalog import model
from .ledger import Clock, decide, evidence
from .models import DutyOffer
from .read import Book
from .roster import Holder, configuration, stamp
from .sources import one


class RosterForm(s.Serializer):
    primary = s.IntegerField(min_value=1)
    alternate = s.IntegerField(min_value=1, allow_null=True)
    dispatch_minutes = s.IntegerField(min_value=1, max_value=43200)
    follow_minutes = s.IntegerField(min_value=1, max_value=525600)
    reason = s.CharField(max_length=500)


class Command(s.Serializer):
    action = s.ChoiceField(
        choices=("propose", "accept", "decline", "withdraw", "wait", "resume", "take")
    )
    basis = s.RegexField(r"^[a-f0-9]{64}$")
    reason = s.CharField(max_length=500)
    recipient = s.IntegerField(min_value=1, required=False)
    follow_at = s.DateTimeField(required=False)


def configure(req):
    require(req, LEADS)
    form = RosterForm(data=req.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    book = Book(req.workspace, timezone.now())
    rule = book.duty
    check_version(req, rule)
    previous = configuration(req.workspace, book.people)
    valid = {p["id"] for p in previous["leads"]}
    a, b = data["primary"], data["alternate"]
    if a not in valid or (b and b not in valid) or a == b:
        raise ValidationError("请选择本机构不同的有效主管或管理员值班。")
    reason = data.pop("reason")
    revise(
        rule,
        primary_id=a,
        alternate_id=b,
        dispatch_minutes=data["dispatch_minutes"],
        follow_minutes=data["follow_minutes"],
    )
    record_event(req, rule, "ownership_roster", reason=reason, before=previous, after=data)
    return configuration(req.workspace, book.people)


def writeable(work, ws):
    if work.resource == "task":
        return (
            model("task")
            .objects.filter(
                workspace=ws, pk=work.target, managed=False, team=None, completed_at=None
            )
            .exists()
        )
    if work.resource == "brief":
        return False
    return not work.source_bound or work.resource in (
        "enquiry",
        "opportunity",
        "shipment",
        "airbooking",
        "carriernotice",
    )


def basis(book, span, work):
    if not work:
        return ""
    offer = book.offers.get(span.pk)
    return digest(
        [
            evidence(span),
            span.version,
            asdict(work),
            book.duty.version,
            [(p.pk, p.role, p.version) for p in book.people.values()],
            [offer.pk, offer.version] if offer else None,
        ]
    )


def offer_basis(book, span, work, sender, recipient):
    return digest(
        [evidence(span), asdict(work), sender.pk, sender.version, recipient.pk, recipient.version]
    )


def panel(req, book, span, work):
    actor = req.member
    can_control = actor.pk == span.owner_id or actor.role in LEADS
    pending = book.offers.get(span.pk)
    actions = []
    eligible = []
    if work and work.stage == span.stage:
        if pending:
            if actor.pk == pending.recipient_id:
                actions.append("decline")
                sender = book.people.get(pending.sender_id)
                if (
                    sender
                    and pending.basis == offer_basis(book, span, work, sender, actor)
                    and work.permits(actor)
                    and writeable(work, book.ws)
                ):
                    actions.append("accept")
            if can_control:
                actions.append("withdraw")
        elif can_control:
            actions.append("resume" if span.waiting else "wait")
            if writeable(work, book.ws):
                for person in book.people.values():
                    if work.permits(person):
                        if person.pk != span.owner_id:
                            eligible.append(stamp(person))
                        elif span.capacity == "dispatch" and actor.pk == span.owner_id:
                            actions.append("take")
                if eligible:
                    actions.append("propose")
    return dict(actions=actions, candidates=eligible, basis=basis(book, span, work))


def propose(req, book, span, work, person, reason):
    if not person or not work.permits(person) or not writeable(work, book.ws):
        raise ValidationError("接收人无法承接该项工作，请核对岗位和来源。")
    if span.owner_id != req.member.pk and req.member.role not in LEADS:
        raise PermissionDenied()
    if person.pk == span.owner_id:
        raise ValidationError("接收人已经是当前负责人。")
    if span.pk in book.offers:
        raise Conflict("当前责任仍有交接待确认，请核实后再安排。")
    offer = DutyOffer.objects.create(
        workspace=book.ws,
        span=span,
        sender=req.member,
        recipient=person,
        recipient_version=person.version,
        basis=offer_basis(book, span, work, req.member, person),
        requested_at=book.now,
        respond_by=book.now + timedelta(minutes=book.duty.dispatch_minutes),
        reason=reason,
    )
    record_event(
        req,
        offer,
        "duty_propose",
        span.number,
        source=span.resource,
        target_id=span.target,
        previous=span.owner_id,
        recipient=person.pk,
        reason=reason,
    )
    return offer


def take_source(req, work, reason):
    # These are the same direct assignments supported by the staff handover.
    # Other domains retain their original assignment and review authority.
    if not work.source_bound:
        return
    obj = model(work.resource).objects.get(workspace=req.workspace, pk=work.target)
    if work.resource == "enquiry":
        from ..rfq.actions import commit_assignment
        from ..rfq.progress import records

        item = records(req.workspace, details=True).get(pk=work.target)
        commit_assignment(req, item, item.rfq, req.member, reason, accepted=True)
    elif work.resource == "opportunity":
        from ..sales.service import activity

        activity(req, obj, dict(kind="handover", owner=req.member, evidence=reason), accepted=True)
    elif work.resource in ("task", "shipment", "airbooking", "carriernotice"):
        if obj.owner_id != req.member.pk:
            revise(obj, owner=req.member)
    else:
        raise PermissionDenied()
    record_event(
        req,
        obj,
        "duty_take",
        work.number,
        previous=work.member,
        recipient=req.member.pk,
        reason=reason,
    )


def change(req, resource, target):
    form = Command(data=req.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    action, reason = data["action"], data["reason"]
    book = Book(req.workspace, timezone.now())
    book.resources = [resource]
    book.targets = [target]
    span = book.get(req, resource, target)
    check_version(req, span)
    work = one(req.workspace, resource, target, book.now, book.people)
    if span.until or not work or data["basis"] != basis(book, span, work):
        raise Conflict("办理依据已更新，请重新核对人员、期限和来源。")
    allowed = panel(req, book, span, work)["actions"]
    if action not in allowed:
        if action == "accept" and "decline" in allowed:
            raise Conflict("交接依据已变化，请退回后重新发起。")
        raise PermissionDenied()
    if (action == "propose") != ("recipient" in data) or action != "wait" and "follow_at" in data:
        raise ValidationError("当前操作与所填接收人或跟进时间不一致。")
    if action == "propose":
        offer = propose(req, book, span, work, book.people.get(data["recipient"]), reason)
        return dict(id=span.pk, offer=offer.pk, action=action)
    offer = book.offers.get(span.pk)
    if action in ("decline", "withdraw", "accept"):
        decide(
            offer,
            {"accept": "accepted", "decline": "declined", "withdraw": "withdrawn"}[action],
            req.member.pk,
            book.now,
            reason,
        )
        record_event(
            req,
            offer,
            "duty_" + action,
            span.number,
            previous=span.owner_id,
            recipient=offer.recipient_id,
            reason=reason,
        )
        if action != "accept":
            return dict(id=span.pk, action=action)
    journal = active_write.get()
    clock = Clock(
        req.workspace, book.people, book.duty, book.now, req.member.pk, journal.uid, reason
    )
    if action in ("wait", "resume"):
        follow = data.get("follow_at")
        if follow and (follow <= book.now or follow.year >= 9999):
            raise ValidationError("请选择有效的未来跟进时间。")
        if follow and follow > span.due:
            raise ValidationError("跟进时间不能晚于已有处理期限。")
        new = clock.replacement(
            work,
            span,
            wait=reason if action == "wait" else "",
            revised_due=follow
            or (span.source_due or span.expected if action == "resume" else span.due),
            force=True,
        )
    else:
        take_source(req, work, reason)
        latest = one(req.workspace, resource, target, book.now, book.people)
        if not latest or latest.stage != work.stage or not latest.permits(req.member):
            raise Conflict()
        holder = Holder(
            req.member,
            "review" if work.review else "handle",
            "source" if work.source_bound else "accepted",
        )
        new = clock.replacement(latest, span, holder=holder, force=True)
    clock.replace(span, new, action)
    record_event(
        req,
        new,
        "ownership_" + action,
        span.number,
        source=span.resource,
        target_id=span.target,
        previous=span.owner_id,
        recipient=new.owner_id,
        reason=reason,
        prior_span=span.pk,
        before_due=span.due,
        due=new.due,
        digest=digest(evidence(new)),
    )
    return dict(id=new.pk, action=action)

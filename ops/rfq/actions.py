# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Business actions on a live enquiry. Scope, lock and idempotency come from Scoped."""

from datetime import UTC

from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.exceptions import ValidationError

from ..access import LEADS, Conflict, record_event, require, revise
from ..foundation.fingerprints import native
from ..sales import service as pipeline
from ..sales.models import LOST
from ..sales.offers import CHANNELS
from .models import RfqEvent, RfqFile
from .progress import holder, manager, project, reference
from .routing import staff


class Guard(s.Serializer):
    basis = s.RegexField(r"^[a-f0-9]{64}$")


class WithReason(Guard):
    evidence = s.CharField(max_length=600)


class Assign(WithReason):
    owner = s.IntegerField(min_value=1, max_value=2**63 - 1)


class Promise(WithReason):
    price_due = s.DateTimeField()


class Contact(WithReason):
    kind = s.ChoiceField(choices=("response", "clarify", "note", "follow"))
    channel = s.ChoiceField(choices=CHANNELS, required=False)
    recipient = s.CharField(max_length=180, required=False)
    happened_at = s.DateTimeField(required=False)
    next_step = s.CharField(max_length=240)
    next_at = s.DateTimeField()


class Alternative(s.Serializer):
    id = s.IntegerField()
    version = s.IntegerField()


class Loss(WithReason):
    reason = s.ChoiceField(choices=LOST)
    alternatives = Alternative(many=True)


class Reopen(Assign):
    next_step = s.CharField(max_length=240)
    next_at = s.DateTimeField()


def checked(req, item, form, *, reopening=False):
    check = form(data=req.data)
    check.is_valid(raise_exception=True)
    data = check.validated_data
    if data.pop("basis") != reference(item):
        raise Conflict("询价、负责人或关联方案已变更，请刷新后重新核对。")
    status = project(item, timezone.now(), role=req.member.role)
    if (reopening and status["stage"] != "lost") or (not reopening and not status["active"]):
        raise ValidationError("当前询价状态不能办理此操作。")
    case = getattr(item, "rfq", None)
    if not case:
        case = RfqFile.objects.create(workspace=req.workspace, enquiry=item, rule={"legacy": True})
    return case, data


def log(req, item, kind, evidence, **details):
    event = RfqEvent.objects.create(
        workspace=req.workspace,
        actor=req.member,
        enquiry=item,
        kind=kind,
        evidence=evidence,
        details=native(details),
    )
    record_event(
        req,
        item.rfq,
        "rfq_" + kind,
        label=item.number,
        enquiry=item.pk,
        event=event.pk,
        source_version=item.version,
        evidence=evidence,
        **details,
    )


def eligible(req, pk):
    rep = staff(req.workspace).filter(pk=pk).first()
    if not rep:
        raise ValidationError("请指定有效的销售负责人。")
    return rep


def authorize(req, item):
    rep = holder(item)
    if rep and rep.pk != req.member.pk:
        require(req, LEADS)


def assign(req, item):
    case, data = checked(req, item, Assign)
    previous = manager(item).owner_id
    target = eligible(req, data["owner"])
    authorize(req, item)
    if target.pk == previous:
        raise ValidationError("已经由该同事负责。")
    if target.pk != req.member.pk and previous != req.member.pk:
        require(req, LEADS)
    from ..ownership.actions import propose
    from ..ownership.read import Book
    from ..ownership.sources import one

    book = Book(req.workspace, timezone.now(), resources=("enquiry",))
    span = book.held.get(("enquiry", item.pk))
    if span and span.pk in book.offers:
        raise Conflict("交接尚待接手，请先核对交接记录。")
    if target.pk != req.member.pk:
        if not span:
            raise Conflict("请先核实在办责任。")
        work = one(req.workspace, "enquiry", item.pk, book.now, book.people)
        if not work or work.stage != span.stage:
            raise Conflict()
        propose(req, book, span, work, target, data["evidence"])
        return dict(handover="pending", recipient=target.pk)
    commit_assignment(req, item, case, target, data["evidence"])


def commit_assignment(req, item, case, target, reason, *, accepted=False):
    previous = manager(item).owner_id
    if opp := getattr(item, "opportunity", None):
        pipeline.activity(
            req, opp, dict(kind="handover", owner=target, evidence=reason), accepted=accepted
        )
        revise(case)
    else:
        revise(case, owner=target)
    log(
        req,
        item,
        "assign",
        reason,
        before=previous,
        after=target.pk,
        owner_version=target.version,
    )


def date_check(value):
    now = timezone.now()
    if value.year >= 9999 or now >= value.astimezone(UTC):
        raise ValidationError("请选择有效的未来时刻。")
    return value.astimezone(UTC)


def promise(req, item):
    case, data = checked(req, item, Promise)
    authorize(req, item)
    if project(item, timezone.now(), role=req.member.role)["issued_at"]:
        raise ValidationError("已经出具报价，不能修改首次报价承诺。")
    old = case.price_due
    due = date_check(data["price_due"])
    if old and due > old:
        require(req, LEADS)
    revise(case, price_due=due)
    log(req, item, "deadline", data["evidence"], before=old, after=due, original=case.initial_due)


def contact(req, item):
    case, data = checked(req, item, Contact)
    kind = data.pop("kind")
    evidence = data.pop("evidence")
    now = timezone.now()
    when = data.get("happened_at", now).astimezone(UTC)
    changes = dict(next_step=data["next_step"], next_at=date_check(data["next_at"]))
    if kind != "note":
        if not data.get("channel") or not data.get("recipient"):
            raise ValidationError("请核对对客沟通渠道和收件人。")
        if not item.created_at <= when <= now:
            raise ValidationError("沟通时间须在收到询价之后且不晚于当前时间。")
        changes["contacted_at"] = min(case.contacted_at or when, when)
        changes["waiting_edition"] = item.edition if kind == "clarify" else None
    elif any(key in data for key in ("channel", "recipient", "happened_at")):
        raise ValidationError("内部备注不能登记为客户回复。")
    if not holder(item) and not getattr(item, "opportunity", None):
        from ..ownership.read import awaiting_acceptance

        # A contact can change the facts of a pending offer. It cannot accept it.
        if not awaiting_acceptance(req.workspace, "enquiry", item.pk):
            changes["owner"] = req.member
    revise(case, **changes)
    log(req, item, kind, evidence, **data, edition=item.edition)


def open_versions(item):
    return sorted(
        (
            dict(id=q.pk, version=q.version)
            for q in item.alternatives
            if q.state not in ("void", "won")
        ),
        key=lambda v: v["id"],
    )


def loss(req, item):
    case, data = checked(req, item, Loss)
    authorize(req, item)
    if data["alternatives"] != open_versions(item):
        raise Conflict("待结束的报价与核对清单不一致，请重新确认。")
    if opp := getattr(item, "opportunity", None):
        pipeline.loss(req, opp)
        revise(case, next_step="", next_at=None, waiting_edition=None)
    else:
        for q in item.alternatives:
            if q.state not in ("void", "won"):
                pipeline.check_order(q)
                revise(q, state="void")
                record_event(req, q, "void", reason=data["evidence"], enquiry=item.number)
        revise(item, state="archived")
        record_event(req, item, "archive", reason=data["evidence"])
        revise(
            case,
            loss=data["reason"],
            ended_at=timezone.now(),
            next_step="",
            next_at=None,
            waiting_edition=None,
        )
    log(
        req,
        item,
        "lost",
        data["evidence"],
        reason=data["reason"],
        alternatives=data["alternatives"],
    )


def reopen(req, item):
    require(req, LEADS)
    case, data = checked(req, item, Reopen, reopening=True)
    target = eligible(req, data["owner"])
    due = date_check(data["next_at"])
    if opp := getattr(item, "opportunity", None):
        pipeline.activity(
            req,
            opp,
            dict(
                kind="reopen",
                owner=target,
                evidence=data["evidence"],
                next_step=data["next_step"],
                next_on=timezone.localdate(due),
            ),
        )
    elif case.loss and item.state == "archived":
        revise(item, state="reviewed" if item.reviewed_by_id else "new")
        record_event(req, item, "reopen", reason=data["evidence"])
    else:
        raise Conflict()
    revise(
        case,
        loss="",
        ended_at=None,
        owner=target,
        next_step=data["next_step"],
        next_at=due,
        waiting_edition=None,
    )
    log(
        req,
        item,
        "reopen",
        data["evidence"],
        owner=target.pk,
        next_at=due,
        next_step=data["next_step"],
    )

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Named review or pricing handover. Normal authority over the resulting record still applies."""

from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

from .. import product
from ..access import (
    COMMERCIAL,
    DESK,
    FINANCE,
    LEADS,
    SALES,
    STAFF,
    Conflict,
    record_event,
    revise,
    scoped,
)
from ..models import Membership, PlanAssignment
from ..records import text_input


def roles(p, purpose):
    if p.state != "review":
        return ()
    if purpose == "price":
        return (
            SALES if p.kind == "quote" and not p.priced and p.brief.get("block") == "desk" else ()
        )
    if purpose != "review" or not any(not a.get("task") for a in p.brief.get("actions", [])):
        return ()
    if p.kind in ("bill", "prebill"):
        return FINANCE
    if p.kind == "quote":
        return SALES if p.priced else DESK
    return tuple(role for role in STAFF if not p.priced or role in COMMERCIAL)


def pending(p):
    return p.assignments.filter(state="open").select_related("recipient__user").first()


def active(x):
    return x.recipient.active and x.recipient.user.is_active and x.recipient.role == x.role


def may_send(req, p):
    return req.member.role in LEADS or p.actor_id == req.member.pk and req.member.role in STAFF


def summary(req, p):
    history = []
    current = None
    for x in p.assignments.select_related("sender__user", "recipient__user", "responder__user"):
        data = dict(
            id=x.pk,
            purpose=x.purpose,
            role=x.role,
            sender=x.sender.user.get_username(),
            recipient=x.recipient.user.get_username(),
            created=x.created_at,
            due_on=x.due_on,
            state=x.state,
            note=x.note,
            responder=x.responder.user.get_username() if x.responder_id else "",
            answered=x.answered,
            reason=x.reason,
        )
        if x.state == "open":
            current = dict(
                **data,
                available=active(x),
                mine=active(x) and x.recipient_id == req.member.pk,
                recall=may_send(req, p),
            )
        else:
            history.append(data)
    choices = {}
    if not current and may_send(req, p):
        for purpose in ("price", "review"):
            options = roles(p, purpose)
            if options:
                choices[purpose] = options
    can_act = req.member.role in STAFF and (
        not current or current["mine"] and current["purpose"] == "review"
    )
    return dict(
        current=current,
        history=history,
        choices=choices,
        can_act=can_act,
        can_revise=can_act and not current,
    )


def route(req, p):
    if not may_send(req, p):
        raise PermissionDenied("请由原经办人或本机构主管办理移交。")
    if p.state != "review" or pending(p):
        raise Conflict("只能移交当前未被指派的待确认方案。")
    recipient = scoped(req, Membership, req.data.get("recipient"))
    purpose = req.data.get("purpose")
    if (
        recipient.pk in (p.actor_id, req.member.pk)
        or not recipient.active
        or not recipient.user.is_active
        or recipient.role not in product.roles(req.workspace)
        or recipient.role not in roles(p, purpose)
    ):
        raise ValidationError("请选择本机构另一位有当前办理权限的成员。")
    due = serializers.DateField().run_validation(req.data.get("due_on"))
    if due < timezone.localdate():
        raise ValidationError("请使用今天或之后的期限。")
    x = PlanAssignment.objects.create(
        workspace=req.workspace,
        sender=req.member,
        recipient=recipient,
        role=recipient.role,
        plan=p,
        purpose=purpose,
        due_on=due,
        note=text_input(req, "note", 600),
    )
    revise(p)
    record_event(
        req,
        p,
        "refer",
        assignment=x.pk,
        recipient=x.recipient_id,
        role=x.role,
        purpose=x.purpose,
        due=x.due_on,
    )


def close(req, p, x, state, reason):
    if not x:
        return
    revise(x, state=state, responder=req.member, answered=timezone.now(), reason=reason)
    record_event(req, p, "refer_" + state, assignment=x.pk, recipient=x.recipient_id)


def release(req, p):
    x = pending(p)
    if p.state != "review" or not x:
        raise Conflict("此方案当前没有待办移交。")
    action = req.data.get("decision")
    if not (
        action == "recalled"
        and may_send(req, p)
        or action == "returned"
        and req.member.pk == x.recipient_id
        and active(x)
    ):
        raise PermissionDenied("请由移交方收回，或由当前接收人退回。")
    close(req, p, x, action, text_input(req, "reason", 600))
    revise(p)


def authorize(req, p, operation):
    x = pending(p)
    if not x:
        if operation == "price":
            raise Conflict("本次移交已结束。")
        return None
    if (
        not active(x)
        or x.recipient_id != req.member.pk
        or operation == "revise"
        or operation != x.purpose
        or x.role not in roles(p, x.purpose)
    ):
        raise Conflict("请由指定岗位按移交目的办理。如需修订，请先退回或收回。")
    return x


def price(req, p):
    from .actions import propose, recheck

    x = authorize(req, p, "price")
    recheck(req, p)
    note = text_input(req, "reason", 600)
    if req.data.get("verified") is not True:
        raise ValidationError("请先确认委托原文、当前客户和全部核定字段。")
    payload = dict(p.inputs)
    # A model receipt is personal. Only explicit verification can carry those fields to a new actor.
    if payload.pop("reading", None):
        payload["fields"] = {
            **payload.get("fields", {}),
            **{
                k: p.brief["facts"][k]
                for k, source in p.brief["sources"].items()
                if source == "model" and k in p.brief["facts"]
            },
        }
    new = propose(req, p, forwarded=payload)
    if (
        not new.priced
        or new.customer_id != p.customer_id
        or new.enquiry_id != p.enquiry_id
        or new.brief["facts"] != p.brief["facts"]
    ):
        raise Conflict("本地核价依据变化，请先退回核实。")
    revise(p, selected_by=req.member, selected_at=timezone.now())
    close(req, p, x, "priced", note)
    return new

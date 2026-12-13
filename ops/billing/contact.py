# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A delivery receipt is a fact supplied by the operator, never a side effect of printing."""

from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..access import FINANCE, record_event, revise
from ..models import Membership
from ..records import ScopedKey
from .models import BillContact
from .service import check_state, note


class Handover(serializers.Serializer):
    event = serializers.ChoiceField(choices=("delivered", "disputed", "resolved"))
    occurred_on = serializers.DateField()
    channel = serializers.ChoiceField(
        choices=("email", "portal", "edi", "courier", "meeting", "phone", "other")
    )
    party = serializers.CharField(max_length=160)
    evidence = serializers.CharField(max_length=300)
    reason = note()
    owner = ScopedKey(queryset=Membership.objects.filter(role__in=FINANCE), required=False)
    due_on = serializers.DateField(required=False)


def update(req, b):
    form = Handover(data=req.data, context={"request": req})
    form.is_valid(raise_exception=True)
    data = form.validated_data
    kind = data["event"]
    check_state(
        b,
        ("held",)
        if kind == "resolved"
        else ("issued", "held")
        if kind == "delivered"
        else ("issued",),
    )
    if not b.issue_on <= data["occurred_on"] <= timezone.localdate():
        raise ValidationError("记录日期应在账单日与今天之间。")
    if kind != "delivered" and not data["reason"]:
        raise ValidationError("请填写具体事项。")
    if kind != "delivered":
        last = b.contacts.exclude(event="delivered").first()
        if last and data["occurred_on"] < last.occurred_on:
            raise ValidationError("争议进度不能早于上一次处置。")
    if kind == "disputed":
        if not any(row.charge.state == "invoiced" for row in b.current_lines):
            raise ValidationError("当前无未结余额，如需更正请先核对收付款。")
        if not data.get("owner") or not data.get("due_on") or data["due_on"] < data["occurred_on"]:
            raise ValidationError("请指定财务跟进人和不早于记录日的处置期限。")
    else:
        data.pop("owner", None)
        data.pop("due_on", None)
    if kind == "resolved" and last and last.delivery_id:
        data["delivery_id"] = last.delivery_id
        data["public_note"] = serializers.CharField(max_length=300).run_validation(
            req.data.get("reply")
        )
    item = BillContact.objects.create(workspace=req.workspace, bill=b, actor=req.member, **data)
    revise(b, state={"disputed": "held", "resolved": "issued"}.get(kind, b.state))
    record_event(
        req,
        b,
        kind,
        contact=item.pk,
        delivery=item.delivery_id,
        reply=item.public_note,
        evidence=item.evidence,
        reason=item.reason,
        owner=item.owner_id,
        due=item.due_on,
    )


def list_contacts(b):
    return [
        dict(
            id=x.pk,
            event=x.event,
            party=x.party,
            actor=x.actor.user.username if x.actor_id else x.delivery.portal.username,
            delivery=x.delivery.number if x.delivery_id else "",
            reply=x.public_note if x.actor_id else "",
            occurred_on=x.occurred_on,
            channel=x.channel,
            evidence=x.evidence,
            reason=x.reason,
            owner=x.owner.user.username if x.owner_id else "",
            due_on=x.due_on,
        )
        for x in b.contacts.select_related("actor__user", "owner__user", "delivery__portal")
    ]

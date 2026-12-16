# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Use configured routing only at receipt. Recommend a live rep without assigning on read."""

from datetime import timedelta

from django.db.models import Count, F, Q
from rest_framework import serializers as s
from rest_framework.exceptions import ValidationError

from ..access import SALES, Conflict, record_event, revise
from ..foundation.fingerprints import native
from ..models import Enquiry, Membership
from ..movement import Direction, Mode
from ..sales.views import person
from .models import RfqFile, RfqPolicy


def staff(ws):
    return Membership.objects.filter(
        workspace=ws, active=True, user__is_active=True, role__in=SALES
    ).select_related("user")


def effective(ws):
    return RfqPolicy.objects.filter(workspace=ws).first() or RfqPolicy(workspace=ws, version=0)


def settings(ws):
    rule = effective(ws)
    return dict(
        version=rule.version,
        reply_minutes=rule.reply_minutes,
        price_minutes=rule.price_minutes,
        warning_minutes=rule.warning_minutes,
        routes=rule.routes,
    )


def route(rule, item):
    for entry in rule.routes:
        if all(
            not entry[key] or item.fields.get(key) == entry[key] for key in ("mode", "direction")
        ):
            return entry
    return None


def register(item, *, actor=None):
    rule = effective(item.workspace)
    match = route(rule, item)
    who = staff(item.workspace).filter(pk=match["owner"]).first() if match else None
    price_due = item.created_at + timedelta(minutes=rule.price_minutes)
    return RfqFile.objects.create(
        workspace=item.workspace,
        enquiry=item,
        owner=who,
        rule=dict(
            version=rule.version,
            matched=match,
            assigned=who.pk if who else None,
            assigned_version=who.version if who else None,
            reply_minutes=rule.reply_minutes,
            price_minutes=rule.price_minutes,
            warning_minutes=rule.warning_minutes,
            brief_actor=actor.pk if actor else None,
        ),
        reply_due=item.created_at + timedelta(minutes=rule.reply_minutes),
        initial_due=price_due,
        price_due=price_due,
        warning_minutes=rule.warning_minutes,
    )


class Route(s.Serializer):
    mode = s.ChoiceField(choices=Mode.choices, allow_blank=True)
    direction = s.ChoiceField(choices=Direction.choices, allow_blank=True)
    owner = s.IntegerField(min_value=1, max_value=2**63 - 1)


class Targets(s.Serializer):
    version = s.IntegerField(min_value=0)
    reply_minutes = s.IntegerField(min_value=1, max_value=43200)
    price_minutes = s.IntegerField(min_value=1, max_value=43200)
    warning_minutes = s.IntegerField(min_value=1, max_value=43200)
    routes = Route(many=True, max_length=60)
    reason = s.CharField(max_length=300)


def configure(req):
    form = Targets(data=req.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    rule = effective(req.workspace)
    if data.pop("version") != rule.version:
        raise Conflict()
    reason = data.pop("reason")
    if max(data["reply_minutes"], data["warning_minutes"]) > data["price_minutes"]:
        raise ValidationError("首响时限和预警窗口不能超过报价时限。")
    seen = set()
    owners = set(staff(req.workspace).values_list("pk", flat=True))
    for entry in data["routes"]:
        if entry["owner"] not in owners:
            raise ValidationError("请指定有效的销售负责人。")
        key = (entry["mode"], entry["direction"])
        if any((not m or m == key[0]) and (not d or d == key[1]) for m, d in seen):
            raise ValidationError("已有更早的分派规则覆盖这个范围，请调整顺序或删除重复项。")
        seen.add(key)
    before = settings(req.workspace)
    revise(rule, **data)
    record_event(req, rule, "rfq_policy", reason=reason, before=before, after=native(data))
    return settings(req.workspace)


def candidates(ws, customer=None):
    # Pipeline ownership replaces the initial assignee. Never count alternatives as work.
    work = (
        Enquiry.objects.filter(workspace=ws)
        .exclude(state__in=["archived", "won"])
        .exclude(opportunity__phase="lost")
    )
    load = {}
    for cases, field in (
        (work.filter(opportunity=None), "rfq__owner_id"),
        (work.filter(opportunity__isnull=False), "opportunity__owner_id"),
    ):
        for row in cases.values(rep=F(field)).annotate(
            active=Count("pk"), known=Count("pk", filter=Q(customer_id=customer))
        ):
            key = row["rep"]
            total, same = load.get(key, (0, 0))
            load[key] = total + row["active"], same + (row["known"] if customer else 0)
    result = []
    for member in staff(ws):
        total, same = load.get(member.pk, (0, 0))
        result.append(
            dict(id=member.pk, name=person(member), role=member.role, load=total, same=same)
        )
    return sorted(result, key=lambda x: (not x["same"], x["load"], x["id"]))

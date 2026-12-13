# SPDX-FileCopyrightText: 2026 yangbobo2021
from zoneinfo import ZoneInfo

from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..access import OPERATIONS, Conflict, positive_id
from ..models import Customer, Role
from ..movement import Mode
from ..regions import COUNTRY_CODES
from .models import OfficeLink

READERS = (*OPERATIONS, Role.SERVICE, Role.AUDITOR)
OPTIONS = ("parties", "references", "master", "documents", "progress")


class Scope(serializers.Serializer):
    modes = serializers.ListField(
        child=serializers.ChoiceField(choices=Mode.values), max_length=len(Mode), allow_empty=False
    )
    fields = serializers.ListField(
        child=serializers.ChoiceField(choices=OPTIONS), max_length=len(OPTIONS), default=list
    )
    agent = serializers.IntegerField(min_value=1, max_value=2**63 - 1)

    def validate(self, data):
        for field in ("modes", "fields"):
            if len(set(data[field])) != len(data[field]):
                raise ValidationError({field: "请移除重复选项。"})
        return data


class Invite(Scope):
    kind = serializers.ChoiceField(choices=["group", "agent"])
    target = serializers.RegexField(r"^[A-Z0-9][A-Z0-9_-]{1,23}$")
    country = serializers.ChoiceField(choices=COUNTRY_CODES)
    until = serializers.DateField()


def choice(d):
    return {k: d[k] for k in ("modes", "fields")}


def office(w):
    return {"name": w.name, "code": w.code, "country": w.country, "time_zone": w.time_zone}


def local_agent(p):
    return {
        "id": p.pk,
        "name": p.name,
        "number": p.number,
        "country": p.country,
        "registration": p.registration,
    }


def account(w, p):
    return {
        "office": office(w),
        "agent": local_agent(p),
        "parent": w.parent_id,
        "training": w.training,
    }


def eligible(p, local, foreign):
    return (
        p.workspace_id == local.pk
        and p.active
        and not p.duplicate_of_id
        and "agent" in p.relations
        and (not p.country or p.country == foreign)
    )


def agent(request, pk, country):
    p = get_object_or_404(Customer, workspace=request.workspace, pk=positive_id(pk))
    if not eligible(p, request.workspace, country):
        raise ValidationError({"agent": "请指定有效的代理档案，并核对对方所在地区。"})
    return p


def belongs(a, b):
    return (
        a.parent_id == b.pk
        or b.parent_id == a.pk
        or (a.parent_id is not None and a.parent_id == b.parent_id)
    )


def matches(link, other):
    here = link.workspace
    return (
        here.pk != other.pk
        and here.training == other.training
        and other.code == link.target
        and other.country == link.country
        and (link.kind == "agent" or belongs(here, other))
    )


def status(link):
    if link.state == "closed":
        return link.state
    today = timezone.localdate(timezone=ZoneInfo(link.opened["office"]["time_zone"]))
    if link.until < today or (link.state == "invited" and link.claim_by <= timezone.now()):
        return "expired"
    a = link.workspace
    p = link.recipient_agent
    if not eligible(p, a, link.country) or account(a, p) != link.opened:
        return "changed"
    if link.destination_id:
        b = link.destination
        s = link.sender_agent
        if not matches(link, b) or not eligible(s, b, a.country) or account(b, s) != link.received:
            return "changed"
    return link.state


def require_active(link, mode=None, fields=()):
    if status(link) != "active":
        raise Conflict("交接授权未生效、失效或已终止，请重新核对。")
    if (mode is not None and mode not in link.accepted["modes"]) or set(fields) - set(
        link.accepted["fields"]
    ):
        raise ValidationError("运输方式或共享内容超出约定范围。")


def links(lock=False):
    qs = OfficeLink.objects.select_related(
        "workspace", "recipient_agent", "sender_agent", "destination"
    )
    return qs.select_for_update(of=("self",)) if lock else qs


def for_office(w, lock=False):
    return links(lock).filter(Q(workspace=w) | Q(destination=w))


def invitation(request, lock=False):
    code = serializers.UUIDField().run_validation(request.data.get("code"))
    link = get_object_or_404(links(lock), code=code)
    if not matches(link, request.workspace) or status(link) != "invited":
        raise Http404
    return link


def describe(link, w, lead=False, preview=False):
    outgoing = w.pk == link.workspace_id
    other = (
        link.received.get("office", {"name": "", "code": link.target, "country": link.country})
        if outgoing
        else link.opened["office"]
    )
    state = status(link)
    public = {
        "peer": other,
        "kind": link.kind,
        "state": state,
        "version": link.version,
        "scope": link.accepted or link.offer,
        "until": link.until,
        "zone": link.opened["office"]["time_zone"],
        "claim_by": link.claim_by if state == "invited" else None,
    }
    if preview:
        return public
    local = link.opened if outgoing else link.received
    return {
        **public,
        "id": link.pk,
        "number": link.number if outgoing else link.alias,
        "direction": "out" if outgoing else "in",
        "agent": local["agent"],
        "offer": link.offer,
        "code": str(link.code) if outgoing and lead and state == "invited" else "",
    }

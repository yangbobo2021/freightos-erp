# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Named business definitions are immutable to readers. Additional user filters can only narrow them."""

import re
import unicodedata

from django.db.models import Q
from django.http import Http404
from rest_framework import serializers as s
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from ..access import LEADS, Conflict, positive_id
from ..actions.definition import check_keys
from ..semantics.catalogue import INTERNAL
from ..teamwork.models import DeskTeam
from .models import BusinessConcept

HIDDEN = (PermissionDenied, ValidationError, NotFound, Http404, Conflict)


def teams(req):
    qs = DeskTeam.objects.filter(workspace=req.workspace, active=True)
    if req.member.role not in LEADS:
        qs = qs.filter(seats__workspace=req.workspace, seats__member=req.member, seats__active=True)
    return qs.order_by("name", "pk")


def key(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def available(req):
    items = (
        BusinessConcept.objects.filter(workspace=req.workspace, active=True)
        .select_related("team", "editor__user")
        .order_by("title", "id")
    )
    if req.member.role not in LEADS:
        items = items.filter(Q(team=None) | Q(team__in=teams(req)))
    return items


def can(req, term):
    return req.member.role in INTERNAL and (
        req.member.role in LEADS or not term.roles or req.member.role in term.roles
    )


def ref(term):
    return dict(id=term.pk, version=term.version)


def label(term):
    return dict(**ref(term), title=term.title, summary=term.summary, kind=term.parameters["kind"])


def describe(term):
    return dict(
        **label(term),
        roles=term.roles,
        team=term.team_id,
        team_name=term.team.name if term.team else None,
        parameters=term.parameters,
        editor=term.editor.user.get_full_name() or term.editor.user.username,
        updated_at=term.updated_at,
        active=term.active,
    )


def initial(term):
    """Use a reference, never a mutable copy of the published filter."""
    spec = term.parameters
    display = {k: v for k, v in spec.get("definition", {}).items() if k in ("chart", "mark")}
    return {
        **{k: v for k, v in spec.items() if k in ("kind", "columns", "sort", "group", "layout")},
        "definition": dict(concept=ref(term), **display),
    }


def reference(raw):
    if not isinstance(raw, str) or not re.fullmatch(r"[1-9]\d{0,18}\.[1-9]\d{0,9}", raw):
        raise ValidationError("请使用带有版本的企业口径。")
    index, version = raw.split(".")
    return dict(id=positive_id(index), version=positive_id(version))


def token(term):
    return f"{term.pk}.{term.version}"


def resolve(req, raw, kind):
    check_keys(raw, ("id", "version"))
    pk = positive_id(raw.get("id"))
    version = positive_id(raw.get("version"))
    term = available(req).filter(pk=pk).first()
    if not term or not can(req, term):
        raise NotFound()
    if version != term.version:
        raise Conflict("企业口径已经修订，请重新选择当前版本。")
    spec = term.parameters
    if spec.get("kind") != kind or "concept" in spec.get("definition", {}):
        raise ValidationError("请核对口径适用对象，不得嵌套引用。")
    return term


class Definition(s.Serializer):
    title = s.CharField(max_length=80, min_length=2)
    summary = s.CharField(max_length=320)
    team = s.IntegerField(allow_null=True, required=False, min_value=1, max_value=2**63 - 1)
    roles = s.ListField(
        required=False, child=s.ChoiceField(choices=INTERNAL), max_length=len(INTERNAL)
    )
    view = s.DictField()
    digest = s.RegexField("^[0-9a-f]{64}$")

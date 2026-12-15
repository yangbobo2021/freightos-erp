# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Resolve public object names only after membership and workspace checks."""

from django.shortcuts import get_object_or_404
from rest_framework.exceptions import NotFound

from .. import product
from ..access import positive_id
from ..semantics.catalogue import SUBJECTS, permitted_fields
from ..semantics.fields import snapshot


def subject_for(request, key):
    subject = SUBJECTS.get(key) if isinstance(key, str) else None
    if not subject or request.member.role not in subject.roles:
        raise NotFound()
    return subject


def query_for(request, subject):
    if request.member.role not in subject.roles:
        raise NotFound()
    qs = subject.model.objects.filter(workspace=request.workspace)
    if subject.key == "tasks":
        return product.tasks(request.workspace, qs)
    return qs


def current(request, key, pk):
    spec = subject_for(request, key)
    fields = permitted_fields(spec, request.member.role)
    obj = get_object_or_404(query_for(request, spec).only(*fields), pk=positive_id(pk))
    values = snapshot(obj, fields)
    return dict(
        kind=key,
        id=obj.pk,
        number=str(values[spec.identity]),
        version=obj.version,
        path=spec.path(values),
        values=values,
    )

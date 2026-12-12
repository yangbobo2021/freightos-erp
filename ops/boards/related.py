# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Discover connected work using the same company scopes and filters as the target screen."""

import re
from collections import defaultdict

from django.db.models import CharField, Q, Value
from django.db.models.functions import Cast
from django.http import Http404
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import Scoped, scoped
from ..models import Consol, Container, Customer, Shipment, Task
from .base import BOARDS, route
from .forms import pair

SCOPES = {
    "customers": (Customer, "customer"),
    "shipments": (Shipment, "shipment"),
    "consols": (Consol, "consol"),
    "containers": (Container, "container"),
}


def linked(query, fields, pk):
    if isinstance(fields, str):
        fields = (fields,)
    expr = Q()
    for key in fields:
        expr |= Q(**{key: pk})
    return query.filter(expr)


def sets_for(request, key, pk):
    """One bounded union across visible boards, with at most five records per family."""
    queries = []
    for slug, cls in BOARDS.items():
        field = cls.filters.get(key)
        if request.member.role not in cls.read or not field:
            continue
        board = cls(request)
        scoped_ids = linked(board.query(), field, pk).order_by("-pk").values("pk").distinct()[:5]
        title = next((k for k in ("number", "code") if hasattr(cls.model, k)), "pk")
        status = Cast("state", CharField()) if cls.states else Value("", output_field=CharField())
        q = (
            cls.model.objects.filter(workspace=request.workspace, pk__in=scoped_ids)
            .order_by()
            .values_list(
                Value(slug, output_field=CharField()), "pk", Cast(title, CharField()), status
            )
        )
        queries.append(q)
    buckets = defaultdict(list)
    if queries:
        for slug, ident, name, stage in (
            queries[0].union(*queries[1:], all=True) if len(queries) > 1 else queries[0]
        ):
            labels = BOARDS[slug].states or {}
            buckets[slug].append(
                {
                    "id": ident,
                    "to": route(slug, ident),
                    "name": name,
                    "state": pair(labels.get(stage, "")),
                }
            )
    for slug in BOARDS:
        if slug in buckets:
            rows = sorted(buckets[slug], key=lambda row: -row["id"])
            yield {
                "slug": slug,
                "title": pair(BOARDS[slug].title),
                "url": f"{route(slug)}?{key}={pk}",
                "more": len(rows) > 4,
                "records": rows[:4],
            }


class Related(Scoped, APIView):
    def get(self, request, scope, pk):
        if scope not in SCOPES:
            raise Http404
        model, key = SCOPES[scope]
        scoped(request, model, pk)
        return Response(list(sets_for(request, key, pk)))


def pending(request):
    tasks = Task.objects.filter(
        workspace=request.workspace, managed=True, completed_at=None, work_link__startswith="/work/"
    ).order_by("due_on", "priority", "pk")
    for item in tasks[:60]:
        match = re.fullmatch(r"/work/([a-z0-9-]+)/([1-9][0-9]{0,17})", item.work_link)
        cls = BOARDS.get(match[1]) if match else None
        if not cls or request.member.role not in cls.read:
            continue
        if not cls(request).query().filter(pk=int(match[2])).exists():
            continue
        yield dict(
            type="operation",
            id=item.pk,
            number=item.number,
            label=item.title,
            kind="action",
            due=item.due_on,
            link=item.work_link,
        )

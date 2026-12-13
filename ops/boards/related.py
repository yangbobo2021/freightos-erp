# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Discover connected work using the same company scopes and filters as the target screen."""

import re
from collections import defaultdict
from itertools import islice

from django.core import signing
from django.db.models import CharField, Q, Value
from django.db.models.functions import Cast
from django.http import Http404
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import product
from ..access import STAFF, Scoped, require, scoped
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
        if (
            request.member.role not in cls.read
            or not field
            or not product.permitted(request.workspace, cls)
        ):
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
        rows = list(sets_for(request, key, pk))
        if key == "shipment":
            from ..handover.desk import adjacent

            rows.extend(adjacent(request, pk))
        return Response(rows)


def permitted_batch(request, tasks):
    """Resolve all visible work targets once per batch, keeping task order."""
    targets = defaultdict(set)
    for item in tasks:
        match = re.fullmatch(r"/work/([a-z0-9-]+)/([1-9][0-9]{0,17})", item.work_link)
        cls = BOARDS.get(match[1]) if match else None
        if cls and request.member.role in cls.read and product.permitted(request.workspace, cls):
            targets[cls].add(int(match[2]))
    queries = [
        cls(request)
        .query()
        .filter(pk__in=ids)
        .order_by()
        .values_list(Value(cls.slug, output_field=CharField()), "pk")
        for cls, ids in targets.items()
    ]
    if queries:
        allowed = {route(slug, pk) for slug, pk in queries[0].union(*queries[1:], all=True)}
        yield from (item for item in tasks if item.work_link in allowed)


def pending(request, q="", mine=False, after=None):
    tasks = Task.objects.filter(
        workspace=request.workspace, managed=True, completed_at=None, work_link__startswith="/work/"
    ).order_by("due_on", "priority", "pk")
    if mine:
        tasks = tasks.filter(owner=request.member)
    if q:
        tasks = tasks.filter(
            Q(title__icontains=q) | Q(number__icontains=q) | Q(shipment__number__icontains=q)
        )
    if after:
        due, priority, pk = after
        tasks = tasks.filter(
            Q(due_on__gt=due)
            | Q(due_on=due, priority__gt=priority)
            | Q(due_on=due, priority=priority, pk__gt=pk)
        )
    stream = tasks.only("number", "title", "work_link", "due_on", "priority", "owner_id").iterator(
        chunk_size=40
    )
    while batch := list(islice(stream, 40)):
        for item in permitted_batch(request, batch):
            yield dict(
                type="operation",
                id=item.pk,
                number=item.number,
                label=item.title,
                kind="action",
                due=item.due_on,
                link=item.work_link,
                mine=item.owner_id == request.member.pk,
                priority=item.priority,
            )


class Backlog(Scoped, APIView):
    salt = "ops.work.backlog"
    size = 12

    def get(self, request):
        require(request, STAFF)
        q = request.query_params.get("q", "").strip()
        mine = request.query_params.get("mine") == "1"
        if len(q) > 150:
            raise ValidationError("请输入 150 字以内的任务或业务编号。")
        scope = [request.member.pk, request.member.role, q, mine]
        after = None
        if cursor := request.query_params.get("after"):
            try:
                if len(cursor) > 2048:
                    raise signing.BadSignature()
                ctx, after = signing.loads(cursor, salt=self.salt)
                if ctx != scope:
                    raise signing.BadSignature()
            except signing.BadSignature as exc:
                raise ValidationError("查询条件已更改，请返回首页。") from exc
        batch = list(islice(pending(request, q, mine, after), self.size + 1))
        next_key = ""
        if len(batch) > self.size:
            batch.pop()
            last = batch[-1]
            key = [str(last["due"]), last["priority"], last["id"]]
            next_key = signing.dumps([scope, key], salt=self.salt)
        return Response({"queue": batch, "next": next_key})

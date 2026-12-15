# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Business definitions are changed only through the proposal and execution contract."""

from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError

from ..access import LEADS, Conflict, record_event, require, revise
from ..foundation.fingerprints import native
from . import concepts, library
from .models import BusinessConcept
from .service import Query


def readable(req, term):
    if not concepts.can(req, term):
        return False
    try:
        Query(req, term.parameters)
    except concepts.HIDDEN:
        return False
    return True


def dictionary(req, kind=None):
    lead = req.member.role in LEADS
    items = concepts.available(req)
    if kind:
        items = items.filter(parameters__kind=kind)
    return dict(
        results=[
            dict(**concepts.describe(t), view=concepts.initial(t))
            for t in items
            if readable(req, t)
        ],
        publish=lead,
        roles=list(concepts.INTERNAL) if lead else [],
        teams=list(concepts.teams(req).values("id", "name")) if lead else [],
    )


def publish(req, term=None):
    require(req, LEADS)
    data = concepts.Definition().run_validation(req.data)
    name = concepts.key(data["title"])
    if (
        len(name) < 2
        or len(name) > 320
        or any(ord(c) < 32 or c in "《》「」“”" for c in data["title"])
    ):
        raise ValidationError("请使用简短、无书名号和换行的口径名称。")
    roles = sorted(data.get("roles", []))
    team = None
    if data.get("team") is not None:
        team = get_object_or_404(concepts.teams(req), pk=data["team"])
    if len(set(roles)) != len(roles):
        raise ValidationError("请移除重复的使用岗位。")
    other = BusinessConcept.objects.filter(workspace=req.workspace, name_key=name, active=True)
    if term:
        other = other.exclude(pk=term.pk)
    if other.exists():
        raise Conflict("机构已有同名业务口径。")
    view = data["view"]
    library.guard(req, view, live=True)
    query = Query(req, view)
    if query.term or query.root.at or term and term.parameters["kind"] != query.view["kind"]:
        raise ValidationError("请使用同一业务对象的独立实时条件发布口径。")
    if not query.view.get("filters") and not any(
        query.view.get("definition", {}).get(k) for k in ("where", "calculations", "metrics")
    ):
        raise ValidationError("请指定业务条件或需要计算的指标。")
    query.run()
    if query.result["digest"] != data["digest"]:
        raise Conflict("业务样本已变，请刷新并复核口径。")
    fields = dict(
        title=data["title"],
        name_key=name,
        summary=data["summary"],
        team=team,
        roles=roles,
        editor=req.member,
        parameters=native(query.view),
        result_hash=data["digest"],
        counts=query.result["counts"],
    )
    if term:
        revise(term, **fields)
    else:
        term = BusinessConcept.objects.create(workspace=req.workspace, **fields)
    record_event(
        req,
        term,
        "concept_publish",
        version=term.version,
        team=term.team_id,
        roles=term.roles,
        digest=term.result_hash,
    )
    return concepts.describe(term)


def retire(req, term):
    require(req, LEADS)
    from rest_framework import serializers as s

    reason = s.CharField(max_length=300).run_validation(req.data.get("reason"))
    revise(term, active=False, editor=req.member)
    record_event(req, term, "concept_retire", version=term.version, reason=reason)
    return concepts.describe(term)


def guard_report(req, value):
    return Query(req, dict(kind="shipments", definition=dict(concept=concepts.reference(value))))


def report_scope(req, value):
    query = guard_report(req, value).run()
    term = query.term
    membership = frozenset(row.values["id"] for row in query.buckets[True])
    details = {
        **concepts.label(term),
        "token": concepts.token(term),
        "counts": query.result["counts"],
        "digest": query.result["digest"],
        "parameters": term.parameters,
        "metrics": query.result["totals"],
    }
    return membership, details


def review_assignment(req, job, raw):
    from ..actions.definition import check_keys
    from ..models import Task

    check_keys(raw, ("view", "digest"))
    view = raw.get("view")
    library.guard(req, view, live=True)
    query = Query(req, view)
    if not query.term or query.view["kind"] != "shipments":
        raise ValidationError("请从企业口径中的单票交办。")
    query.run()
    if raw.get("digest") != query.result["digest"] or not any(
        row.values["id"] == job.pk for row in query.buckets[True]
    ):
        raise Conflict("单票不在当前结果内或数据已变化，请重新核对。")
    source = f"concept-{query.term.pk}"
    if Task.objects.filter(
        workspace=req.workspace, shipment=job, source=source, completed_at=None
    ).exists():
        raise Conflict("本票在该口径下已有待办复核任务。")
    return source, dict(**concepts.ref(query.term), digest=raw["digest"])

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Compare explicitly selected offices of one company using their local reports."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import COMMERCIAL, LEADS, Conflict, Scoped, positive_id, require
from ..application.scopes import token
from ..foundation.fingerprints import digest
from ..models import Membership, Role
from ..report_read import consistent_read
from .definitions import Totals
from .engine import evaluate
from .views import REPORTS, validated

ROLES = (*LEADS, Role.AUDITOR)
MAX_OFFICES = 30
REPORT_KEYS = (
    "volume",
    "service",
    "ocean",
    "sailings",
    "air",
    "flights",
    "forward",
    "porttime",
    "profit",
    "costs",
    "postings",
    "billflow",
    "feecheck",
    "quotes",
    "tasks",
    "cases",
    "carriage",
    "carriercost",
    "contractcost",
    "advice",
)
SPECS = {r.key: r for r in REPORTS if r.key in REPORT_KEYS}
FACETS = (
    "mode",
    "direction",
    "category",
    "carrier",
    "from_country",
    "to_country",
    "origin",
    "destination",
    "lane",
    "equipment",
    "channel",
    "reply_channel",
    "booked_by",
    "vessel",
    "voyage",
    "attention",
    "history_size",
    "kind",
    "leg",
    "side",
    "service",
    "reply",
    "state",
)
CONDITIONS = {
    "report",
    "from_on",
    "through",
    "by",
    "metric",
    "currency",
    *("f_" + k for k in FACETS),
}


def invalid():
    return ValidationError("请先核对所选分支和比较条件。")


def denied():
    return PermissionDenied("请仅选择同一公司内本人有管理或审计权限的机构。")


def roster(req):
    require(req, ROLES)
    here = req.workspace
    parent = here.parent_id if here.entity_type == "branch" else here.pk
    if here.training or not parent:
        raise denied()
    # A separately incorporated subsidiary may share a parent. Its business stays separate.
    members = (
        Membership.objects.filter(
            Q(workspace_id=parent, workspace__entity_type="company")
            | Q(workspace__parent_id=parent, workspace__entity_type="branch"),
            workspace__training=False,
            user=req.user,
            active=True,
            role__in=ROLES,
        )
        .select_related("workspace")
        .order_by("workspace__code", "workspace_id")
    )
    offices = {m.workspace_id: m for m in members}
    if here.pk not in offices or offices[here.pk].role != req.member.role:
        raise denied()
    return offices


def identity(member):
    w = member.workspace
    return dict(
        id=w.pk,
        name=w.name,
        code=w.code,
        country=w.country,
        zone=w.time_zone,
        role=member.role,
        entity=w.entity_type,
        currency=w.base_currency,
    )


def catalog(req):
    allowed = roster(req)
    return dict(
        offices=[identity(m) for m in allowed.values()],
        limit=MAX_OFFICES,
        filters=FACETS,
        reports=[
            SPECS[key].metadata()
            for key in REPORT_KEYS
            if key in SPECS and SPECS[key].available(req.member.role, req.commercial)
        ],
    )


def selection(req, params):
    members = roster(req)
    raw = params.get("offices", "")
    if not isinstance(raw, str) or len(raw) > MAX_OFFICES * 20:
        raise invalid()
    ids = raw.split(",")
    if not 2 <= len(ids) <= MAX_OFFICES:
        raise ValidationError("请明确选择 2 至 30 个不同机构。")
    picks = {positive_id(k) for k in ids}
    if len(picks) != len(ids):
        raise invalid()
    if not picks <= members.keys():
        raise denied()
    spec = SPECS.get(params.get("report"))
    if not spec or not params.get("from_on") or not params.get("through"):
        raise invalid()
    if set(params) - CONDITIONS - {"offices"}:
        raise ValidationError("分支对照不支持所选筛选条件。")
    if not spec.financial and "currency" in params:
        raise invalid()
    if spec.financial and not params.get("currency"):
        raise ValidationError("请为分支金额对照明确选择一种原币。")
    selected = [m for k, m in members.items() if k in picks]
    return selected, {k: v for k, v in params.items() if k in CONDITIONS}


class Rollup:
    """Never average office-level percentages, or sum their rounded averages."""

    def __init__(self, measures):
        self.current = Totals(measures)
        self.previous = Totals(measures)

    def add(self, values, before):
        (self.previous if before else self.current).add(values)

    def result(self):
        return dict(current=self.current.summary(), previous=self.previous.summary())


def location(member, args, buckets, facets):
    office = member.workspace
    actor = SimpleNamespace(workspace=office, member=member, commercial=member.role in COMMERCIAL)
    q = validated(actor, args)
    measures = q.report.measures
    for country in (None, office.country):
        if country not in buckets:
            buckets[country] = Rollup(measures)
    distinct = [m.key for m in measures if m.mode == "distinct"]

    def collect(row, before):
        values = row.values
        if distinct:
            # A job handled at both ends of a lane is work at each office.
            values = dict(values)
            for key in distinct:
                if values.get(key):
                    values[key] = [(office.pk, x) for x in values[key]]
        buckets[None].add(values, before)
        buckets[office.country].add(values, before)

    data = evaluate(office, q, {"limit": "1"}, on_fact=collect)
    for name, menu in data["facets"].items():
        if name in FACETS:
            for entry in menu["choices"]:
                facets[name][entry["key"]] = entry["label"]

    scope = {k: v for k, v in q.scope().items() if k in CONDITIONS}
    previous = dict(scope, from_on=str(q.previous), through=str(q.start - timedelta(days=1)))
    return (
        scope,
        data["report"],
        (data["previous_from"], data["previous_through"]),
        dict(
            **identity(member),
            current=data["current"],
            previous=data["previous"],
            digest=data["digest"],
            today=data["today"],
            # The destination must use this office. The UI requires an explicit switch.
            to=f"/analytics/office/{office.pk}?" + urlencode(scope),
            prior=f"/analytics/office/{office.pk}?" + urlencode(previous),
            other_currencies=sorted(set(q.money.native_units) - {q.money.target})
            if q.money
            else [],
        ),
    )


def deviations(entry, totals, measures):
    # Always compare the published values for the same period, including the office itself.
    result = {}
    for m in measures:
        if m["mode"] not in ("mean", "rate", "ratio"):
            continue
        key = m["key"]
        here = entry["current"]["measures"][key]["value"]
        overall = totals["current"]["measures"][key]["value"]
        result[key] = (
            format(Decimal(here) - Decimal(overall), "f")
            if here is not None and overall is not None
            else None
        )
    return result


def compare(req, params):
    selected, args = selection(req, params)
    buckets, offices = {}, []
    facets = defaultdict(dict)
    checks = []
    for member in selected:
        with timezone.override(ZoneInfo(member.workspace.time_zone)):
            scope, report, comparison, office = location(member, args, buckets, facets)
        offices.append(office)
        checks.append((member.pk, member.version, member.workspace.version, office["digest"]))
    scope["offices"] = ",".join(str(w["id"]) for w in offices)
    total = buckets.pop(None).result()
    by_country = [dict(country=k, **v.result()) for k, v in sorted(buckets.items())]
    for place in [*by_country, *offices]:
        place["vs_total"] = deviations(place, total, report["measures"])
    result = dict(
        scope=scope,
        report=report,
        offices=offices,
        regions=by_country,
        previous_from=comparison[0],
        previous_through=comparison[1],
        **total,
        facets={
            name: [
                dict(key=k, label=label) for k, label in sorted(menu.items(), key=lambda x: x[1])
            ]
            for name, menu in facets.items()
        },
    )
    return dict(
        result,
        digest=digest((req.workspace.pk, req.user.pk, checks, result)),
        as_of=timezone.now().isoformat(),
    )


def handle(req, data):
    return token(req, dict(branches=data["scope"], digest=data["digest"]))


class Branches(Scoped, APIView):
    @consistent_read
    def get(self, request):
        args = request.query_params
        if any(len(entries) != 1 for _, entries in args.lists()):
            raise invalid()
        if args.get("meta") == "1" and len(args) == 1:
            return Response(catalog(request))
        params = args.dict()
        exporting = params.pop("export", None)
        lang = params.pop("lang", "zh")
        check = params.pop("digest", None)
        if exporting is not None and (exporting != "xlsx" or not check):
            raise ValidationError("请先打开分析核对结果，再导出当前视图。")
        result = compare(request, params)
        if check is not None and result["digest"] != check:
            raise Conflict("取数或筛选已变化，请刷新分析再导出。")
        if exporting:
            from .branchbook import download

            return download(result, lang == "en")
        return Response(dict(result, context=handle(request, result)))

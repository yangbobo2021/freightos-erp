# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Workspace-scoped read API. Commercial reports are never sent to an operational account."""

from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import STAFF, Conflict, Scoped, require
from ..application.scopes import report_token
from ..models import Role
from ..report_read import consistent_read
from .aging import AGING, PAYABLE_AGE
from .air import AIR, FLIGHTS
from .billflow import BILLFLOW
from .carriage import CARRIAGE, CARRIER_COST
from .cases import CASES
from .contractcost import CONTRACT_COST
from .desk import QUOTES, TASKS
from .engine import evaluate
from .feecheck import FEECHECK
from .intake import INTAKE
from .jobs import SERVICE, VOLUME
from .modeluse import MODEL_USE
from .ocean import FORWARD, OCEAN
from .porttime import PORT_TIME
from .postings import POSTINGS
from .profit import COSTS, PROFIT
from .query import parse
from .recommendations import EFFECTIVENESS
from .sailings import SAILINGS
from .valuation import bind
from .workbook import download

READERS = (*STAFF, Role.AUDITOR, Role.VIEWER)
REPORTS = (
    VOLUME,
    SERVICE,
    TASKS,
    CASES,
    QUOTES,
    PROFIT,
    COSTS,
    BILLFLOW,
    FEECHECK,
    POSTINGS,
    AGING,
    PAYABLE_AGE,
    AIR,
    FLIGHTS,
    OCEAN,
    FORWARD,
    SAILINGS,
    PORT_TIME,
    CARRIAGE,
    CARRIER_COST,
    CONTRACT_COST,
    EFFECTIVENESS,
    INTAKE,
    MODEL_USE,
)


def visible(request):
    require(request, READERS)
    return {r.key: r for r in REPORTS if r.available(request.member.role, request.commercial)}


def validated(request, params):
    reports = visible(request)
    key = params.get("report", "volume")
    if key not in reports:
        raise ValidationError("报表不可用。")
    q = parse(reports[key], params)
    q.reader = (request.member.pk, request.member.role)
    if "concept" in params:
        if key not in ("volume", "service", "profit"):
            raise ValidationError("所选报表没有可复用的单票口径。")
        from ..explore.publication import report_scope

        q.cohort, q.concept = report_scope(request, params["concept"])
    return bind(request, q, params)


class Operations(Scoped, APIView):
    @consistent_read
    def get(self, request):
        args = request.query_params
        if args.get("meta") == "1":
            return Response(dict(reports=[r.metadata() for r in visible(request).values()]))
        q = validated(request, args)
        if args.get("export"):
            return download(request.workspace, q, args)
        data = evaluate(request.workspace, q, args)
        if args.get("digest") and data["digest"] != args["digest"]:
            raise Conflict("数据或筛选条件已变化，请重新核对。")
        data["question_context"] = report_token(request, data)
        return Response(data)

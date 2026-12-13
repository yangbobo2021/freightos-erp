# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Workspace-scoped read API. Commercial reports are never sent to an operational account."""

from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import STAFF, Conflict, Scoped, require
from ..models import Role
from ..report_read import consistent_read
from .air import AIR, FLIGHTS
from .desk import QUOTES, TASKS
from .engine import evaluate
from .jobs import SERVICE, VOLUME
from .ocean import FORWARD, OCEAN
from .query import parse

READERS = (*STAFF, Role.AUDITOR, Role.VIEWER)
REPORTS = (VOLUME, SERVICE, TASKS, QUOTES, AIR, FLIGHTS, OCEAN, FORWARD)


def visible(request):
    require(request, READERS)
    return {r.key: r for r in REPORTS if not r.commercial or request.commercial}


def validated(request, params):
    reports = visible(request)
    key = params.get("report", "volume")
    if key not in reports:
        raise ValidationError("报表不可用。")
    return parse(reports[key], params)


class Operations(Scoped, APIView):
    def get(self, request):
        args = request.query_params
        if args.get("meta") == "1":
            return Response(dict(reports=[r.metadata() for r in visible(request).values()]))
        q = validated(request, args)
        if args.get("export"):
            raise ValidationError("当前操作仅支持在线核对。")
        data = consistent_read(evaluate)(request.workspace, q, args)
        if args.get("digest") and data["digest"] != args["digest"]:
            raise Conflict("数据或筛选条件已变化，请重新核对。")
        return Response(data)

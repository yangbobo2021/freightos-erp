# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import LEADS, Scoped, check_version, require, scoped
from ..report_read import consistent_read
from .config import describe, metadata, save, teams
from .history import report
from .models import TaskAllocation
from .planner import build, case, loads, queue


def team_for(req, pk):
    require(req, LEADS)
    return get_object_or_404(teams(req.workspace), pk=pk if 0 < pk < 2**63 else 0)


class Teams(Scoped, APIView):
    write_roles = LEADS

    @consistent_read
    def get(self, request):
        require(request, LEADS)
        return Response(metadata(request, request.query_params.get("simple") != "1"))

    def post(self, request):
        return Response(save(request))


class Options(serializers.Serializer):
    q = serializers.CharField(allow_blank=True, max_length=140, default="")
    scope = serializers.ChoiceField(
        choices=["unowned", "team", "any", "available"], default="unowned"
    )
    page = serializers.IntegerField(min_value=1, max_value=1000000, default=1)


class Dispatch(Scoped, APIView):
    @consistent_read
    def get(self, request, pk):
        team = team_for(request, pk)
        form = Options(data=request.query_params)
        form.is_valid(raise_exception=True)
        opt = form.validated_data
        q = queue(request.workspace).select_related("shipment").defer("notes", "customer_draft")
        if opt["scope"] == "unowned":
            q = q.filter(owner=None)
        elif opt["scope"] == "team":
            q = q.filter(team=team)
        if term := opt["q"]:
            q = q.filter(
                Q(title__icontains=term)
                | Q(number__icontains=term)
                | Q(shipment__number__icontains=term)
                | Q(shipment__customer_name__icontains=term)
            )
        open_load = loads(request.workspace)
        team_info = describe(team)
        for s in team_info["seats"]:
            s["open"] = open_load[s["member"]]
        start = 30 * (opt["page"] - 1)
        scoped_rows = []
        for t in q.iterator(chunk_size=500):
            item = case(t, team)
            if opt["scope"] in ("any", "team") or item["applicable"]:
                scoped_rows.append(item)
        scoped_rows.sort(key=lambda r: (r["target"], r["priority"], r["id"]))
        return Response(
            dict(
                team=team_info,
                count=len(scoped_rows),
                now=timezone.now(),
                results=scoped_rows[start : start + 30],
            )
        )


class Suggest(Scoped, APIView):
    readonly_post = True
    commit = False
    write_roles = LEADS

    @consistent_read
    def post(self, request, pk):
        team = team_for(request, pk)
        check_version(request, team)
        return Response(build(request, team, self.commit))


class Assign(Suggest):
    readonly_post = False
    commit = True


class Performance(Scoped, APIView):
    @consistent_read
    def get(self, request, pk):
        team = team_for(request, pk)
        return Response(report(request, team))


class Reasoning(Scoped, APIView):
    def get(self, request, pk):
        require(request, LEADS)
        row = scoped(request, TaskAllocation, pk)
        return Response(
            dict(
                assigned=row.created_at,
                basis=row.basis,
                by=row.actor_id,
                method=row.method,
                reason=row.reason,
            )
        )

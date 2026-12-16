# SPDX-FileCopyrightText: 2026 yangbobo2021
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import Scoped
from ..application.subjects import current
from ..explore.service import DEFAULTS
from ..metrics.views import visible
from ..semantics.catalogue import allowed
from ..semantics.fields import describe
from ..semantics.procedures import definitions
from .commands import for_member


class Directory(Scoped, APIView):
    def get(self, request):
        role = request.member.role
        actions = {}
        for cmd in for_member(request):
            actions.setdefault(cmd.kind, []).append(cmd.code)
        return Response(
            dict(
                workspace=request.workspace.pk,
                time_zone=request.workspace.time_zone,
                role=role,
                guidance=[d.public(role) for d in definitions(role).values()]
                if request.query_params.get("guidance") == "1"
                else [],
                reports=[r.metadata() for r in visible(request).values()]
                if request.query_params.get("reports") == "1"
                else [],
                subjects=[
                    {
                        **describe(s, role),
                        "defaults": DEFAULTS[s.key].split(),
                        "actions": actions.get(s.key, []),
                    }
                    for s in allowed(role).values()
                ],
            )
        )


class RecordFacts(Scoped, APIView):
    def get(self, request, kind, pk):
        return Response(current(request, kind, pk))

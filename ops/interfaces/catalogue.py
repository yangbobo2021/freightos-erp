# SPDX-FileCopyrightText: 2026 yangbobo2021
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import Scoped
from ..application.subjects import current
from ..semantics.catalogue import allowed
from ..semantics.fields import describe


class Directory(Scoped, APIView):
    def get(self, request):
        role = request.member.role
        return Response(
            dict(
                workspace=request.workspace.pk,
                time_zone=request.workspace.time_zone,
                role=role,
                subjects=[describe(s, role) for s in allowed(role).values()],
            )
        )


class RecordFacts(Scoped, APIView):
    def get(self, request, kind, pk):
        return Response(current(request, kind, pk))

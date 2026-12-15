# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read-only directory over HTTP. Changes use the Business Action API."""

from django.shortcuts import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import LEADS, Scoped, require
from ..actions.definition import check_keys
from ..explore import concepts, publication
from ..report_read import consistent_read


class Concepts(Scoped, APIView):
    write_roles = LEADS

    @consistent_read
    def get(self, request):
        require(request, concepts.INTERNAL)
        check_keys(request.query_params, ("kind",))
        return Response(
            publication.dictionary(request, request.query_params.get("kind")),
            headers={"Cache-Control": "private, no-store"},
        )

    def get_object(self):
        require(self.request, LEADS)
        return get_object_or_404(concepts.available(self.request), pk=self.kwargs["pk"])

    def create(self, request):
        return Response(publication.publish(request), status=201)

    def publish(self, request, pk):
        return Response(publication.publish(request, self.get_object()))

    def retire(self, request, pk):
        return Response(publication.retire(request, self.get_object()))

# SPDX-FileCopyrightText: 2026 yangbobo2021
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import LEADS, STAFF, Scoped, require
from ..report_read import consistent_read
from . import actions, reports
from .roster import configuration, serving


class Responsibilities(Scoped, APIView):
    write_roles = STAFF

    @consistent_read
    def get(self, request, resource=None, target=None):
        require(request, STAFF)
        if not resource:
            return Response(reports.listing(request))
        return Response(reports.detail(request, resource, target))

    def post(self, request, resource, target):
        return Response(actions.change(request, resource, target))


class Roster(Scoped, APIView):
    write_roles = LEADS

    @consistent_read
    def get(self, request):
        require(request, LEADS)
        return Response(configuration(request.workspace, serving(request.workspace)))

    def post(self, request):
        return Response(actions.configure(request))


class Bottlenecks(Scoped, APIView):
    @consistent_read
    def get(self, request):
        return Response(reports.bottlenecks(request))

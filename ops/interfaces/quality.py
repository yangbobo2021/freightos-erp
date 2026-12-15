# SPDX-FileCopyrightText: 2026 yangbobo2021
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import Scoped
from ..quality.dashboard import report
from ..report_read import consistent_read


class Quality(Scoped, APIView):
    @consistent_read
    def get(self, request):
        return Response(report(request), headers={"Cache-Control": "private, no-store"})

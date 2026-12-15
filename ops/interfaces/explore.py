# SPDX-FileCopyrightText: 2026 yangbobo2021
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import Scoped
from ..actions.definition import check_keys
from ..explore.expressions import invalid
from ..explore.service import Query
from ..explore.workbook import workbook
from ..report_read import consistent_read


class Explore(Scoped, APIView):
    readonly_post = True

    @consistent_read
    def post(self, request):
        data = request.data
        check_keys(data, ("view", "page", "limit", "digest", "sample", "export"))
        if "export" in data and data["export"] != "xlsx":
            raise invalid("export")
        result = Query(request, data.get("view")).run()
        if "export" in data:
            return workbook(result, data.get("digest"))
        return Response(result.page(data), headers={"Cache-Control": "private, no-store"})

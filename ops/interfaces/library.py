# SPDX-FileCopyrightText: 2026 yangbobo2021
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import Scoped
from ..actions.definition import check_keys
from ..explore import library
from ..report_read import consistent_read
from ..semantics.catalogue import INTERNAL


class Library(Scoped, APIView):
    write_roles = INTERNAL

    @consistent_read
    def get(self, request):
        check_keys(request.query_params, ("pinned",))
        return Response(
            library.directory(request, request.query_params.get("pinned") == "1"),
            headers={"Cache-Control": "private, no-store"},
        )

    def post(self, request):
        item = library.save(request)
        return Response(
            dict(uid=item.uid, version=item.version),
            status=201 if request.data.get("action") == "create" else 200,
        )


class OpenView(Scoped, APIView):
    @consistent_read
    def get(self, request, uid):
        item = library.resolve(request, uid)
        p = request.query_params
        if "snapshot" in p:
            response = library.frozen(request, item, p)
        else:
            check_keys(p, ())
            response = library.detail(request, item)
        return Response(response, headers={"Cache-Control": "private, no-store"})

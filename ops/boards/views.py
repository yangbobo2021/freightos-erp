# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.http import Http404
from django.urls import path
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import Scoped
from ..air import files, flights, handling, incidents, stock, units  # noqa: F401
from ..contracts import agreements, draws, offices, pools  # noqa: F401
from ..models import Role
from ..sea import bookings as ocean_bookings  # noqa: F401
from ..supply import catalog, dispatch, planning, programs  # noqa: F401
from .base import BOARDS, resolve
from .forms import pair
from .related import Related

MODULES = {
    "trade": "商务与运力|Contracts & capacity",
    "supply": "采购与订单|Orders & supply",
    "ocean": "海运运营|Ocean operations",
    "air": "空运运营|Air operations",
}


class Catalog(Scoped, APIView):
    def get(self, request):
        modules = []
        for key, title in MODULES.items():
            resources = [
                b.info()
                for b in BOARDS.values()
                if b.module == key and request.member.role in b.read
            ]
            if resources:
                modules.append({"key": key, "title": pair(title), "boards": resources})
        return Response(modules)


class Items(Scoped, APIView):
    def get(self, request, slug, pk=None):
        board = resolve(request, slug)
        return Response(board.detail(board.obj(pk)) if pk is not None else board.index())


class Act(Scoped, APIView):
    write_roles = tuple(Role)

    def dispatch(self, request, *args, **kwargs):
        board = BOARDS.get(kwargs["slug"])
        action = board and board.commands.get(kwargs["action"])
        self.readonly_post = bool(action and action.preview)
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, slug, pk, action, field=None):
        board = resolve(request, slug)
        obj = board.obj(pk)
        cmd = board.action(action, obj)
        fields = cmd.inputs(board, obj)
        if field:
            for key in field.split("."):
                f = next((item for item in fields if item.key == key), None)
                if not f:
                    raise Http404
                fields = f.children
            if not f.lookup:
                raise Http404
            return Response(f.lookup.options(request, obj))
        return Response(
            {
                **cmd.public(),
                "version": obj.version if obj else None,
                "fields": [f.public() for f in fields],
            }
        )

    def post(self, request, slug, pk, action, field=None):
        if field:
            raise Http404
        board = resolve(request, slug)
        obj = board.obj(pk)
        cmd = board.action(action, obj)
        return Response(
            board.perform(cmd, obj), status=201 if cmd.create and not cmd.preview else 200
        )


urlpatterns = [
    path("related/<slug:scope>/<int:pk>/", Related.as_view()),
    path("work/", Catalog.as_view()),
    path("work/<slug:slug>/", Items.as_view()),
    path("work/<slug:slug>/<int:pk>/", Items.as_view()),
    path("work/<slug:slug>/<int:pk>/<slug:action>/", Act.as_view()),
    path("work/<slug:slug>/<int:pk>/<slug:action>/<str:field>/", Act.as_view()),
]

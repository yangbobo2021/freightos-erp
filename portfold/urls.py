# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.conf import settings
from django.db import connection
from django.http import FileResponse, HttpResponse, JsonResponse
from django.urls import include, path, re_path
from django.views.decorators.cache import never_cache

from ops.accounts import Invites, Session, Team


@never_cache
def index(request):
    file = settings.BASE_DIR / "web/dist/index.html"
    if not file.exists():
        return HttpResponse("Build web assets first.", status=503)
    return FileResponse(file.open("rb"), content_type="text/html; charset=utf-8")


@never_cache
def kit_worker(request):
    script = settings.BASE_DIR / "web/dist/driver-kit/worker.js"
    if not script.exists():
        return HttpResponse("Build web assets first.", status=503)
    return FileResponse(script.open("rb"), content_type="text/javascript; charset=utf-8")


def health(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return JsonResponse({"ok": True})


urlpatterns = [
    path("driver-kit/worker.js", kit_worker),
    path("api/health/", health),
    path("api/session/", Session.as_view()),
    path("api/team/", Team.as_view()),
    path("api/invitations/", Invites.as_view()),
    path("api/", include("ops.urls")),
    re_path(r"^(?!api(?:/|$)|assets/).*$", index),
]

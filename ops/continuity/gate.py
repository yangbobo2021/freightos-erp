# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A short shared admission check, serialized against instance transitions on writes."""

from django.core.management.base import CommandError
from django.db import connection
from django.http import HttpResponse, JsonResponse

from ..foundation.models import InstanceEvent


def lock(*, transition=False):
    # SQLite begins IMMEDIATE transactions before it admits any write.
    # Concurrent PostgreSQL writers share this lock. A service transition waits
    # for them, then excludes new writers while deciding the next state.
    if not connection.in_atomic_block:
        raise RuntimeError("A service transition lock requires a transaction.")
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            if transition:
                cursor.execute("LOCK TABLE ops_instanceevent IN SHARE ROW EXCLUSIVE MODE")
            else:
                cursor.execute("LOCK TABLE ops_instanceevent IN ROW EXCLUSIVE MODE")


def state():
    return InstanceEvent.objects.order_by("-pk").values_list("state", flat=True).first() or "active"


def serving(*, writer=False):
    if writer:
        lock()
    return state() == "active"


def require_active():
    if not serving(writer=connection.in_atomic_block):
        raise CommandError("Instance is paused or sealed. Check departure status.")


def unavailable(request):
    chinese = (
        not getattr(request, "LANGUAGE_CODE", request.headers.get("Accept-Language", ""))
        .lower()
        .startswith("en")
    )
    message = (
        "该实例已暂停服务，请联系管理员。"
        if chinese
        else "Service is paused. Contact your administrator."
    )
    if request.path.startswith("/api/"):
        response = JsonResponse({"ok": False, "detail": message}, status=503)
    else:
        response = HttpResponse(message, status=503, content_type="text/plain; charset=utf-8")
    response["Cache-Control"] = "no-store"
    return response

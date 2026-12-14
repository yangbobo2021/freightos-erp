# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import transaction

from ops.continuity.gate import serving, unavailable


class ServiceAccess:
    """Check login writes in the transaction that also persists the session."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path == "/api/session/" and request.method == "POST":
            with transaction.atomic():
                return self.get_response(request) if serving(writer=True) else unavailable(request)
        if not serving():
            return unavailable(request)
        return self.get_response(request)


class ResponseHeaders:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path.startswith("/api/"):
            response["Cache-Control"] = "private, no-store"
        response["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; object-src 'none'; frame-ancestors 'none'; "
            "base-uri 'self'; form-action 'self'"
        )
        return response

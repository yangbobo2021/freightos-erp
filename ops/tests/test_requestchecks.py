# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exercise request boundaries using synthetic HTTP endpoints in this module alone."""

from django.db import connection, transaction
from django.http import HttpResponse, StreamingHttpResponse
from django.test import Client, override_settings
from django.urls import path

from ops.models import Workspace
from ops.road.models import Fleet
from portfold.forwarding_checks import ExtensionQuery, operator_tables
from portfold.verification import forwarding_only

from .base import BusinessCase


def ordinary(request):
    # A parameter equal to a table name must not resemble a query against that table.
    return HttpResponse(str(Workspace.objects.filter(name="ops_fleet").count()))


def mistake(request):
    Fleet.objects.filter(code="DO-NOT-REPORT").exists()
    return HttpResponse("ok")


def caught(request):
    try:
        Fleet.objects.filter(pk=-1).update(code="DO-NOT-REPORT")
    except AssertionError:
        return HttpResponse("ignored")
    return HttpResponse("ok")


def delayed(request):
    def chunks():
        yield "resource"
        yield str(Fleet.objects.count())

    return StreamingHttpResponse(chunks())


urlpatterns = [
    path("ordinary/", ordinary),
    path("mistake/", mistake),
    path("caught/", caught),
    path("delayed/", delayed),
]


@override_settings(ROOT_URLCONF=__name__)
class RequestChecks(BusinessCase):
    def test_business_requests_detect_reads_and_swallowed_writes_without_exposing_arguments(self):
        with forwarding_only():
            app = Client()
            self.assertEqual(app.get("/ordinary/").content, b"0")
            for url in ("/mistake/", "/caught/"):
                with (
                    self.subTest(url=url),
                    self.assertRaises(ExtensionQuery) as failure,
                    transaction.atomic(),
                ):
                    app.get(url)
                self.assertEqual(
                    str(failure.exception), "Forwarding request used operator tables: ops_fleet"
                )
                self.assertNotIn("DO-NOT-REPORT", str(failure.exception))
                self.assertEqual(app.get("/ordinary/").status_code, 200)

    def test_streamed_response_is_checked_per_chunk_without_wrapping_the_caller(self):
        with forwarding_only():
            before = list(connection.execute_wrappers)
            response = Client().get("/delayed/")
            self.assertEqual(response.status_code, 200)
            parts = iter(response.streaming_content)
            self.assertEqual(next(parts), b"resource")
            self.assertEqual(connection.execute_wrappers, before)
            self.assertFalse(Fleet.objects.exists())
            with self.assertRaisesRegex(ExtensionQuery, "ops_fleet"):
                next(parts)
            self.assertEqual(connection.execute_wrappers, before)
            self.assertFalse(Fleet.objects.exists())

    def test_register_includes_non_board_and_declared_operator_programs(self):
        self.assertTrue(
            {"ops_fleet", "ops_entry", "ops_roadbill", "ops_returnrequest", "ops_tradeinvoice"}
            <= operator_tables()
        )
        self.assertFalse(
            {"ops_shipment", "ops_charge", "ops_freightbill", "ops_task", "ops_brief", "ops_quote"}
            & operator_tables()
        )

# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.urls import path
from rest_framework.response import Response

from . import packpages
from .access import ClientEndpoint, profile
from .advice import Notices as ReceiptNotices
from .grants import ClientManagement
from .home import Home
from .inquiries import Inquiries, Original, Preview
from .invoices import Invoices
from .mailbox import Download, Mailbox
from .prices import Estimate, Prices
from .quotes import Copy, Quotes
from .reconciliation import Statements
from .reservations import Bookings
from .reservations import Preview as BookingCheck
from .services import Services
from .submissions import Papers
from .tracking import Tracking


class Overview(ClientEndpoint):
    def get(self, request):
        return Response(profile(request.portal))


urlpatterns = [
    path("client-access/", ClientManagement.as_view()),
    path("client-access/<int:pk>/", ClientManagement.as_view()),
    path("client/bookings/", Bookings.as_view()),
    path("client/bookings/preview/", BookingCheck.as_view()),
    path("client/bookings/<int:pk>/", Bookings.as_view()),
    path("client/jobs/", Tracking.as_view()),
    path("client/home/", Home.as_view()),
    path("client/bills/", Invoices.as_view()),
    path("client/bills/<int:pk>/", Invoices.as_view()),
    path("client/receipts/", ReceiptNotices.as_view()),
    path("client/receipts/<int:pk>/", ReceiptNotices.as_view()),
    path("client/receipts/<int:pk>/file/", ReceiptNotices.as_view(), {"file": True}),
    path("client/statements/", Statements.as_view()),
    path("client/statements/<int:pk>/", Statements.as_view()),
    path("client/statements/<int:pk>/sheet/", Statements.as_view(), {"sheet": True}),
    path("client/services/", Services.as_view()),
    path("client/services/<int:pk>/", Services.as_view()),
    path("client/jobs/<int:pk>/", Tracking.as_view()),
    path("client/notices/", Mailbox.as_view()),
    path("client/notices/<int:pk>/", Mailbox.as_view()),
    path("client/notices/<int:pk>/files/<int:index>/", Download.as_view()),
    path("client/packing/", packpages.Packing.as_view()),
    path("client/packing/template/", packpages.Template.as_view()),
    path("client/packing/<int:pk>/", packpages.Packing.as_view()),
    path("client/packing/<int:pk>/preview/", packpages.Check.as_view()),
    path("client/packing/<int:pk>/editions/<int:revision>/", packpages.Packing.as_view()),
    path("client/packing/<int:pk>/download/<int:revision>/", packpages.Download.as_view()),
    path("client/papers/", Papers.as_view()),
    path("client/papers/<int:pk>/", Papers.as_view()),
    path("client/papers/<int:pk>/files/<int:revision>/", Papers.as_view()),
    path("client/quotes/", Quotes.as_view()),
    path("client/quotes/<int:pk>/", Quotes.as_view()),
    path("client/quotes/<int:pk>/copy/", Copy.as_view()),
    path("client/prices/", Prices.as_view()),
    path("client/prices/<int:pk>/", Prices.as_view()),
    path("client/prices/<int:pk>/estimate/", Estimate.as_view()),
    path("client/inquiries/", Inquiries.as_view()),
    path("client/inquiries/preview/", Preview.as_view()),
    path("client/inquiries/<int:pk>/", Inquiries.as_view()),
    path("client/inquiries/<int:pk>/files/<int:file>/", Original.as_view()),
    path("client/", Overview.as_view()),
]

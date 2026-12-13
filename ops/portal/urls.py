# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.urls import path
from rest_framework.response import Response

from .access import ClientEndpoint, profile
from .grants import ClientManagement
from .tracking import Tracking


class Overview(ClientEndpoint):
    def get(self, request):
        return Response(profile(request.portal))


urlpatterns = [
    path("client-access/", ClientManagement.as_view()),
    path("client-access/<int:pk>/", ClientManagement.as_view()),
    path("client/jobs/", Tracking.as_view()),
    path("client/jobs/<int:pk>/", Tracking.as_view()),
    path("client/", Overview.as_view()),
]

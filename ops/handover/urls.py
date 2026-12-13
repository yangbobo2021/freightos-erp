# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.urls import path

from .mailbox import Act, Item, Mailbox
from .views import CheckInvitation, Join, LinkAction, Links

urlpatterns = [
    path("transfers/", Mailbox.as_view()),
    path("transfers/<int:pk>/", Item.as_view()),
    path("transfers/<int:pk>/<slug:decision>/", Act.as_view()),
    path("office-links/", Links.as_view()),
    path("office-links/check/", CheckInvitation.as_view()),
    path("office-links/join/", Join.as_view()),
    path("office-links/<int:pk>/<slug:decision>/", LinkAction.as_view()),
]

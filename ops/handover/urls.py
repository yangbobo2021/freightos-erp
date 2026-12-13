# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.urls import path

from .arrival import Preview, Receive, Suggestions
from .files import Decision, Download, Options
from .mailbox import Act, Item, Mailbox
from .progress import Progress
from .views import CheckInvitation, Join, LinkAction, Links

urlpatterns = [
    path("transfers/", Mailbox.as_view()),
    path("transfers/papers/", Options.as_view()),
    path("transfers/<int:pk>/files/<int:slot>/", Download.as_view()),
    path("transfers/<int:pk>/files/<int:slot>/<slug:decision>/", Decision.as_view()),
    path("transfers/<int:pk>/", Item.as_view()),
    path("transfers/<int:pk>/progress/<slug:decision>/", Progress.as_view()),
    path("transfers/<int:pk>/matches/", Suggestions.as_view()),
    path("transfers/<int:pk>/preview/", Preview.as_view()),
    path("transfers/<int:pk>/receive/", Receive.as_view()),
    path("transfers/<int:pk>/<slug:decision>/", Act.as_view()),
    path("office-links/", Links.as_view()),
    path("office-links/check/", CheckInvitation.as_view()),
    path("office-links/join/", Join.as_view()),
    path("office-links/<int:pk>/<slug:decision>/", LinkAction.as_view()),
]

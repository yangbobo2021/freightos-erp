# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A staffing view of the same team seats, with no links to freight or tasks."""

from collections import defaultdict

from django.utils import timezone

from ..access import STAFF
from .models import DeskSeat


def people(workspace, members):
    grouped = defaultdict(list)
    current = timezone.localdate()
    seats = (
        DeskSeat.objects.filter(
            workspace=workspace,
            member__workspace=workspace,
            member__active=True,
            member__user__is_active=True,
            member__role__in=STAFF,
            active=True,
            team__workspace=workspace,
            team__active=True,
        )
        .order_by("team__name", "pk")
        .values_list("member_id", "team__name", "away_until")
    )
    for member, name, away in seats:
        grouped[member].append(
            dict(team=name, away_until=away if away and away >= current else None)
        )
    return [
        dict(
            id=m.pk,
            role=m.role,
            user=m.user_id,
            name=m.user.first_name or m.user.username,
            username=m.user.username,
            active=True,
            seats=grouped[m.pk],
        )
        for m in members.filter(user__is_active=True)
    ]

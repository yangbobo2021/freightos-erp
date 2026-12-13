# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One actual per stage to compare with plans, regardless of repeat receipts."""

from django.db.models import OuterRef, Subquery
from django.utils import timezone

from .models import Milestone, Stage


def actual_days(job):
    today = timezone.localdate()
    dates = {}
    for event in job.milestones.all():
        day = event.occurred_on
        if day <= today and (event.stage not in dates or day < dates[event.stage]):
            dates[event.stage] = day
    return dates


def converted_arrival(workspace):
    first = Milestone.objects.filter(
        workspace=workspace,
        shipment_id=OuterRef("quote__shipment__pk"),
        stage=Stage.ARRIVED,
        occurred_on__lte=timezone.localdate(),
    ).order_by("occurred_on", "pk")
    return Subquery(first.values("occurred_on")[:1])

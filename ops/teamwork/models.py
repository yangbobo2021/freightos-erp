# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m
from django.db.models.functions import Lower

from ..models import Membership, Numbered, Record, Task


class DeskTeam(Numbered):
    name = m.CharField(max_length=100)
    active = m.BooleanField(default=True)
    minutes = m.PositiveIntegerField()
    urgent = m.PositiveIntegerField()
    modes = m.JSONField(default=list)
    directions = m.JSONField(default=list)
    categories = m.JSONField(default=list)
    types = m.JSONField(default=list)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint("workspace", Lower("name"), name="desk_team_name"),
            m.CheckConstraint(
                condition=m.Q(urgent__gte=1, minutes__gte=m.F("urgent")), name="desk_service_target"
            ),
        ]


class DeskSeat(Record):
    team = m.ForeignKey(DeskTeam, on_delete=m.PROTECT, related_name="seats")
    member = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="desk_seats")
    capacity = m.PositiveSmallIntegerField()
    active = m.BooleanField(default=True)
    away_until = m.DateField(null=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["team", "member"], name="desk_seat_once"),
            m.CheckConstraint(condition=m.Q(capacity__gt=0), name="desk_positive_capacity"),
        ]


class TaskAllocation(Record):
    task = m.ForeignKey(Task, on_delete=m.PROTECT, related_name="allocations")
    team = m.ForeignKey(DeskTeam, on_delete=m.PROTECT, related_name="assignments")
    member = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="assignments")
    actor = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+")
    previous = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+", null=True)
    method = m.CharField(max_length=12)
    reason = m.CharField(max_length=300, blank=True)
    # Times are elapsed wall-clock intervals. Do not infer keyboard activity.
    target_at = m.DateTimeField()
    accepted_at = m.DateTimeField(null=True)
    replaced_at = m.DateTimeField(null=True)
    basis = m.JSONField()

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["task"], condition=m.Q(replaced_at=None), name="one_live_assignment"
            )
        ]
        indexes = [
            m.Index(fields=["workspace", "team", "-created_at"]),
            m.Index(fields=["workspace", "member", "-created_at"]),
        ]


class DutyTransfer(Numbered):
    """A fixed record of responsibility handed over. Original approvals stay in place."""

    previous = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+")
    recipient = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+")
    supervisor = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+")
    reason = m.CharField(max_length=400)
    evidence = m.JSONField()

    class Meta(Numbered.Meta):
        indexes = [
            m.Index(fields=["workspace", "previous", "-id"]),
            m.Index(fields=["workspace", "recipient", "-id"]),
        ]

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A responsibility is distinct from permission to perform the source action."""

from uuid import uuid4

from django.db import models as m

from ..foundation.models import Membership, Record

P = m.PROTECT


class DutyRoster(Record):
    primary = m.ForeignKey(Membership, on_delete=P, related_name="+")
    alternate = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    dispatch_minutes = m.PositiveIntegerField(default=60)
    follow_minutes = m.PositiveIntegerField(default=1440)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["workspace"], name="ownership_one_roster"),
            m.CheckConstraint(
                condition=~m.Q(primary=m.F("alternate"))
                & m.Q(dispatch_minutes__gt=0, follow_minutes__gt=0),
                name="ownership_valid_roster",
            ),
        ]


class DutySpan(Record):
    """One half-open holding interval. Several holders can share one stage clock."""

    resource = m.CharField(max_length=64)
    target = m.PositiveBigIntegerField()
    number = m.CharField(max_length=120)
    shipment = m.PositiveBigIntegerField(null=True)
    shipment_number = m.CharField(max_length=48, blank=True)
    path = m.CharField(max_length=300, blank=True)
    stage = m.CharField(max_length=120)
    phase = m.UUIDField(default=uuid4)
    phase_at = m.DateTimeField()
    since = m.DateTimeField()
    until = m.DateTimeField(null=True)
    expected = m.DateTimeField()
    due = m.DateTimeField()
    dispatch_by = m.DateTimeField(null=True)
    source_due = m.DateTimeField(null=True)
    owner = m.ForeignKey(Membership, on_delete=P, related_name="+")
    owner_name = m.CharField(max_length=160)
    allocation = m.ForeignKey("ops.TaskAllocation", on_delete=P, related_name="+", null=True)
    capacity = m.CharField(max_length=16)
    reason = m.CharField(max_length=64)
    waiting = m.CharField(max_length=500, blank=True)
    source_version = m.PositiveIntegerField()
    partial = m.BooleanField(default=False)
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    operation = m.UUIDField(null=True)
    end_operation = m.UUIDField(null=True)
    end_reason = m.CharField(max_length=64, blank=True)
    note = m.CharField(max_length=500, blank=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["workspace", "resource", "target"],
                condition=m.Q(until=None),
                name="one_live_duty_span",
            ),
            m.CheckConstraint(
                condition=m.Q(until__isnull=True) | m.Q(until__gte=m.F("since")),
                name="duty_time_in_order",
            ),
            m.CheckConstraint(condition=m.Q(phase_at__lte=m.F("since")), name="phase_before_duty"),
        ]
        indexes = [
            m.Index(fields=["workspace", "owner", "until", "due"], name="duty_personal_queue"),
            m.Index(fields=["workspace", "resource", "target", "id"], name="duty_trace"),
            m.Index(fields=["workspace", "shipment", "since"], name="duty_freight_time"),
            m.Index(fields=["workspace", "phase"], name="duty_phase"),
        ]


class DutyOffer(Record):
    """A proposal never grants permission or clears the existing holder."""

    span = m.ForeignKey(DutySpan, on_delete=P, related_name="offers")
    sender = m.ForeignKey(Membership, on_delete=P, related_name="+")
    recipient = m.ForeignKey(Membership, on_delete=P, related_name="+")
    recipient_version = m.PositiveIntegerField()
    basis = m.CharField(max_length=64)
    requested_at = m.DateTimeField()
    respond_by = m.DateTimeField()
    reason = m.CharField(max_length=600)
    state = m.CharField(max_length=16, default="pending")
    decision_by = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    decision_at = m.DateTimeField(null=True)
    evidence = m.CharField(max_length=500, blank=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["span"], condition=m.Q(state="pending"), name="one_pending_duty_offer"
            ),
            m.CheckConstraint(
                condition=m.Q(state="pending", decision_at=None)
                | (~m.Q(state="pending") & m.Q(decision_at__isnull=False)),
                name="duty_offer_decision",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "recipient", "state"], name="duty_offers_inbox")]

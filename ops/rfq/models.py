# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..models import Enquiry, Membership, Record

P = m.PROTECT


class RfqPolicy(Record):
    """Office defaults apply once, when a new enquiry arrives."""

    reply_minutes = m.PositiveIntegerField(default=60)
    price_minutes = m.PositiveIntegerField(default=1440)
    warning_minutes = m.PositiveIntegerField(default=30)
    routes = m.JSONField(default=list)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["workspace"], name="rfq_one_policy"),
            m.CheckConstraint(
                condition=m.Q(
                    reply_minutes__gt=0,
                    warning_minutes__gt=0,
                    price_minutes__gte=m.F("reply_minutes"),
                ),
                name="rfq_policy_intervals",
            ),
        ]


class RfqFile(Record):
    """No duplicate shipment, quotation, customer, source document or pipeline stage."""

    enquiry = m.OneToOneField(Enquiry, related_name="rfq", on_delete=P)
    owner = m.ForeignKey(Membership, null=True, related_name="+", on_delete=P)
    rule = m.JSONField(default=dict)
    reply_due = m.DateTimeField(null=True)
    initial_due = m.DateTimeField(null=True)
    price_due = m.DateTimeField(null=True)
    warning_minutes = m.PositiveIntegerField(default=30)
    contacted_at = m.DateTimeField(null=True)
    waiting_edition = m.PositiveIntegerField(null=True)
    next_step = m.CharField(max_length=240, blank=True)
    next_at = m.DateTimeField(null=True)
    loss = m.CharField(max_length=24, blank=True)
    ended_at = m.DateTimeField(null=True)

    class Meta:
        indexes = [
            m.Index(fields=["workspace", "owner", "reply_due"]),
            m.Index(fields=["workspace", "price_due"]),
        ]
        constraints = [
            m.CheckConstraint(
                condition=m.Q(loss="", ended_at=None)
                | (~m.Q(loss="") & m.Q(ended_at__isnull=False)),
                name="rfq_resolution",
            ),
        ]


class RfqEvent(Record):
    enquiry = m.ForeignKey(Enquiry, related_name="rfq_events", on_delete=P)
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    kind = m.CharField(max_length=24)
    evidence = m.CharField(max_length=1200)
    details = m.JSONField(default=dict)

    class Meta:
        ordering = ["-pk"]
        indexes = [m.Index(fields=["workspace", "enquiry", "-id"])]

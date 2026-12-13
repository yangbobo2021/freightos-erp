# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..models import Leg, Membership, Numbered, Record, Shipment
from ..movement import Mode

P = m.PROTECT
RETIRED = ("void", "declined")
FINAL = (*RETIRED, "done")


class CarrierOrder(Numbered):
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="carrier_orders")
    leg = m.ForeignKey(Leg, on_delete=P, null=True, related_name="carrier_orders")
    purpose = m.CharField(max_length=8)
    mode = m.CharField(max_length=12, choices=Mode)
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    basis = m.JSONField()
    state = m.CharField(max_length=14, default="ready")
    carrier = m.CharField(max_length=100)
    service = m.CharField(max_length=120)
    collect = m.CharField(max_length=240)
    deliver = m.CharField(max_length=240)
    contact = m.CharField(max_length=200)
    instructions = m.CharField(max_length=900, blank=True)
    ready_at = m.DateTimeField()
    collect_by = m.DateTimeField()
    due_at = m.DateTimeField()
    sent_to = m.CharField(max_length=200, blank=True)
    tracking = m.CharField(max_length=120, blank=True)
    forecast = m.DateTimeField()
    collected_at = m.DateTimeField(null=True)
    received_at = m.DateTimeField(null=True)
    received = m.PositiveIntegerField(default=0)
    incident = m.CharField(max_length=16, blank=True)
    issues = m.PositiveIntegerField(default=0)
    last_at = m.DateTimeField(null=True)

    class Meta(Numbered.Meta):
        indexes = [
            m.Index(fields=["workspace", "state", "forecast"]),
            m.Index(fields=["workspace", "carrier", "mode"]),
        ]
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["shipment", "purpose"],
                condition=m.Q(leg=None) & ~m.Q(state__in=RETIRED),
                name="active_carriage_task",
            ),
            m.UniqueConstraint(
                fields=["leg"],
                condition=~m.Q(leg=None) & ~m.Q(state__in=RETIRED),
                name="active_carriage_leg",
            ),
            m.CheckConstraint(
                condition=(m.Q(purpose="leg") & ~m.Q(leg=None))
                | m.Q(purpose__in=("first", "main", "last"), leg=None),
                name="carriage_segment",
            ),
            m.CheckConstraint(
                condition=m.Q(ready_at__lte=m.F("collect_by"), collect_by__lt=m.F("due_at")),
                name="carriage_appointment",
            ),
            m.CheckConstraint(
                condition=m.Q(state="done", received_at__isnull=False, received__gt=0)
                | (~m.Q(state="done") & m.Q(received_at=None)),
                name="carriage_completed",
            ),
        ]


class CarrierEvent(Record):
    order = m.ForeignKey(CarrierOrder, on_delete=P, related_name="history")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    at = m.DateTimeField()
    action = m.CharField(max_length=16)
    state = m.CharField(max_length=14)
    person = m.CharField(max_length=200, blank=True)
    pieces = m.PositiveIntegerField(null=True)
    evidence = m.CharField(max_length=300)
    receipt = m.CharField(max_length=120, blank=True)
    incident = m.CharField(max_length=16, blank=True)
    forecast = m.DateTimeField(null=True)

    class Meta:
        ordering = ["pk"]
        constraints = [
            m.UniqueConstraint(
                fields=["order", "receipt"],
                condition=~m.Q(receipt=""),
                name="carriage_pod_reference",
            )
        ]

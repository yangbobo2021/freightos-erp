# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..contracts.models import TariffRevision
from ..models import Customer, Enquiry, Membership, Numbered, Quote, Record, Shipment
from ..movement import Mode

P = m.PROTECT
OPEN = ("lead", "qualified", "offered")
LOST = ("price", "capacity", "timing", "scope", "credit", "postponed", "other")


class Opportunity(Numbered):
    customer = m.ForeignKey(Customer, on_delete=P, related_name="opportunities")
    owner = m.ForeignKey(Membership, on_delete=P, related_name="opportunities")
    enquiry = m.OneToOneField(
        Enquiry, on_delete=P, null=True, blank=True, related_name="opportunity"
    )
    title = m.CharField(max_length=160)
    source = m.CharField(max_length=200)
    requirement = m.CharField(max_length=1200)
    commitment = m.CharField(max_length=800, blank=True)
    mode = m.CharField(max_length=12, choices=Mode, blank=True)
    target_on = m.DateField(null=True, blank=True)
    next_step = m.CharField(max_length=240)
    next_on = m.DateField()
    phase = m.CharField(max_length=12, default="lead")
    shipment = m.OneToOneField(Shipment, on_delete=P, null=True, related_name="opportunity")
    contract = m.OneToOneField(TariffRevision, on_delete=P, null=True, related_name="opportunity")
    outcome = m.JSONField(default=dict, blank=True)
    closed_at = m.DateTimeField(null=True)

    class Meta(Numbered.Meta):
        indexes = [
            m.Index(fields=["workspace", "phase", "next_on"]),
            m.Index(fields=["workspace", "owner", "created_at"]),
        ]
        constraints = [
            *Numbered.Meta.constraints,
            m.CheckConstraint(
                name="sales_resolution",
                condition=(
                    m.Q(phase__in=OPEN, closed_at=None, shipment=None, contract=None)
                    | m.Q(phase="lost", closed_at__isnull=False, shipment=None, contract=None)
                    | m.Q(
                        phase="won", closed_at__isnull=False, shipment__isnull=False, contract=None
                    )
                    | m.Q(
                        phase="won", closed_at__isnull=False, shipment=None, contract__isnull=False
                    )
                ),
            ),
        ]


class Offer(Record):
    opportunity = m.ForeignKey(Opportunity, on_delete=P, related_name="offers")
    quote = m.OneToOneField(Quote, on_delete=P, related_name="offer")
    linked_by = m.ForeignKey(Membership, on_delete=P, related_name="+")


class SalesEvent(Record):
    opportunity = m.ForeignKey(Opportunity, on_delete=P, related_name="events")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    kind = m.CharField(max_length=24)
    evidence = m.CharField(max_length=1200)
    before = m.JSONField(default=dict)
    after = m.JSONField(default=dict)
    facts = m.JSONField(default=dict)

    class Meta:
        ordering = ["-pk"]
        indexes = [m.Index(fields=["opportunity", "-id"])]

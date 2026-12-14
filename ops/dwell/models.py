# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..contracts.models import WorkCalendar
from ..models import Charge, Customer, Membership, Numbered, Record, Shipment
from ..sea.models import SeaUnit

P = m.PROTECT


class DwellTariff(Numbered):
    calendar = m.ForeignKey(WorkCalendar, on_delete=P, related_name="usage_tariffs")
    location = m.CharField(max_length=5)
    carrier = m.CharField(max_length=100, blank=True)
    equipment = m.CharField(max_length=8, blank=True)
    party = m.ForeignKey(Customer, on_delete=P, null=True)
    kind = m.CharField(max_length=16)
    flow = m.CharField(max_length=16)
    currency = m.CharField(max_length=3)
    agreement = m.CharField(max_length=120)
    rule = m.CharField(max_length=160)
    start = m.DateField()
    end = m.DateField()
    start_event = m.CharField(max_length=24)
    stop_event = m.CharField(max_length=24)
    include_start = m.BooleanField()
    include_end = m.BooleanField()
    free = m.PositiveSmallIntegerField()
    free_days = m.CharField(max_length=16)
    charge_days = m.CharField(max_length=16)
    steps = m.JSONField()
    state = m.CharField(max_length=16, default="review")
    source = m.CharField(max_length=300)
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    reviewer = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    review = m.CharField(max_length=300, blank=True)
    withdrawal = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        indexes = [m.Index(fields=["workspace", "state", "location", "flow"])]
        constraints = [
            *Numbered.Meta.constraints,
            m.CheckConstraint(condition=m.Q(end__gte=m.F("start")), name="dwell_tariff_dates"),
        ]


class Assessment(Numbered):
    unit = m.ForeignKey(SeaUnit, on_delete=P, related_name="assessments")
    tariff = m.ForeignKey(DwellTariff, on_delete=P, related_name="assessments")
    side = m.CharField(max_length=2)
    party = m.ForeignKey(Customer, on_delete=P)
    price_date = m.DateField()
    responsibility = m.CharField(max_length=300)
    method = m.CharField(max_length=16)
    authority = m.CharField(max_length=300)
    manual = m.JSONField(default=dict)
    exclusions = m.JSONField(default=list)
    state = m.CharField(max_length=16, default="watch")
    regime = m.CharField(max_length=16)
    revision = m.PositiveIntegerField(default=0)
    currency = m.CharField(max_length=3)
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["unit", "tariff", "side"],
                condition=~m.Q(state="void"),
                name="one_dwell_fee_by_side",
            ),
        ]
        indexes = [m.Index(fields=["unit", "side", "state"])]


class Calculation(Record):
    assessment = m.ForeignKey(Assessment, on_delete=P, related_name="calculations")
    revision = m.PositiveIntegerField()
    requested = m.ForeignKey(Membership, on_delete=P, related_name="+")
    snapshot = m.JSONField()
    gross = m.DecimalField(max_digits=17, decimal_places=3)
    reduction = m.DecimalField(max_digits=17, decimal_places=3)
    net = m.DecimalField(max_digits=17, decimal_places=3)
    request = m.CharField(max_length=300)
    state = m.CharField(max_length=16, default="review")
    reviewer = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    review = m.CharField(max_length=300, blank=True)
    reviewed_at = m.DateTimeField(null=True)
    invoice = m.JSONField(default=dict)
    deadlines = m.JSONField(default=list)

    class Meta:
        ordering = ["-revision"]
        constraints = [
            m.UniqueConstraint(fields=["assessment", "revision"], name="dwell_charge_revision")
        ]


class DwellShare(Record):
    assessment = m.ForeignKey(Assessment, on_delete=P, related_name="shares")
    calculation = m.ForeignKey(Calculation, on_delete=P, related_name="shares")
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="dwell_shares")
    amount = m.DecimalField(max_digits=17, decimal_places=3)
    charge = m.OneToOneField(Charge, on_delete=P, null=True, related_name="dwell_share")

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["calculation", "shipment"], name="one_dwell_share_per_job")
        ]


class PortInvoice(Record):
    """One observed invoice or correction, before any financial posting."""

    calculation = m.ForeignKey(Calculation, on_delete=P, related_name="inspections")
    edition = m.PositiveIntegerField()
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    packet = m.ForeignKey("SupplierPacket", on_delete=P, null=True, related_name="port_reviews")
    received = m.DateField()
    invoice = m.CharField(max_length=100, blank=True)
    document = m.JSONField()
    readings = m.JSONField(default=dict)
    checks = m.JSONField()
    issue_by = m.DateField(null=True)
    file_by = m.DateField(null=True)
    held = m.BooleanField()
    signature = m.CharField(max_length=64)

    class Meta:
        ordering = ["-id"]
        constraints = [
            m.UniqueConstraint(fields=["calculation", "edition"], name="port_review_edition"),
        ]
        indexes = [m.Index(fields=["workspace", "invoice"])]


class FeeDispute(Record):
    calculation = m.ForeignKey(Calculation, on_delete=P, null=True, related_name="claims")
    inspected = m.ForeignKey(PortInvoice, on_delete=P, null=True, related_name="claims")
    file_by = m.DateField(null=True)
    filed = m.DateField(null=True)
    attempts = m.JSONField(default=list)
    correction = m.DecimalField(max_digits=17, decimal_places=3, null=True)
    assessment = m.ForeignKey(Assessment, on_delete=P, related_name="disputes")
    amount = m.DecimalField(max_digits=17, decimal_places=3)
    raised = m.DateField()
    reply_by = m.DateField()
    extensions = m.JSONField(default=list)
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    subject = m.CharField(max_length=300)
    reference = m.CharField(max_length=120)
    evidence = m.CharField(max_length=300)
    previous = m.CharField(max_length=16)
    answered = m.DateField(null=True)
    outcome = m.CharField(max_length=300, blank=True)
    reduction = m.DecimalField(max_digits=17, decimal_places=3, null=True)
    closed_by = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["assessment"], condition=m.Q(answered=None), name="one_open_dwell_dispute"
            )
        ]
        ordering = ["-pk"]

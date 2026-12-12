# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..controls.models import Reviewed
from ..exchange.models import RateSheet
from ..models import Membership, Record, Shipment

P = m.PROTECT


class ParcelProgram(Reviewed):
    code = m.CharField(max_length=40)
    edition = m.CharField(max_length=60)
    scheme = m.CharField(max_length=12)
    jurisdiction = m.CharField(max_length=2)
    mode = m.CharField(max_length=12)
    channel = m.CharField(max_length=160)
    authorization = m.CharField(max_length=160)
    source = m.CharField(max_length=500)
    currency = m.CharField(max_length=3)
    limit = m.DecimalField(max_digits=17, decimal_places=3)
    inclusive = m.BooleanField(default=True)
    aggregate = m.CharField(max_length=12)
    hs_digits = m.PositiveSmallIntegerField()
    excluded = m.JSONField(default=list)
    tax_proof = m.BooleanField(default=True)
    valid_from = m.DateField()
    valid_until = m.DateField()

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "code", "edition"], name="parcel_program_edition"
            ),
            m.UniqueConstraint(
                fields=["workspace", "code"],
                condition=m.Q(state="active"),
                name="parcel_program_active",
            ),
        ]


class ParcelBatch(Reviewed):
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="parcel_batches")
    program = m.ForeignKey(ParcelProgram, on_delete=P, related_name="batches")
    rates = m.ForeignKey(RateSheet, on_delete=P, null=True, related_name="parcel_batches")
    reference = m.CharField(max_length=100)
    filer = m.CharField(max_length=160)
    office = m.CharField(max_length=80)
    applicable_on = m.DateField()
    cutoff = m.DateTimeField()
    record_count = m.PositiveIntegerField()
    parcel_count = m.PositiveIntegerField()
    gross = m.DecimalField(max_digits=13, decimal_places=3)
    amount = m.DecimalField(max_digits=17, decimal_places=3)
    sha256 = m.CharField(max_length=64)
    original = m.TextField()
    snapshot = m.JSONField()
    digest = m.CharField(max_length=64, blank=True)
    verified_by = m.ForeignKey(Membership, null=True, on_delete=P, related_name="+")
    authorized_at = m.DateTimeField(null=True)
    permission = m.CharField(max_length=300, blank=True)
    checks = m.JSONField(default=list)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["shipment"],
                condition=~m.Q(state__in=["void", "rejected"]),
                name="one_live_batch",
            ),
            m.UniqueConstraint(
                fields=["workspace", "reference"],
                condition=~m.Q(state__in=["void", "rejected"]),
                name="parcel_batch_reference",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "cutoff"])]


class ParcelItem(Record):
    batch = m.ForeignKey(ParcelBatch, on_delete=P, related_name="parcels")
    jurisdiction = m.CharField(max_length=2)
    applicable_on = m.DateField()
    tracking = m.CharField(max_length=80)
    identity = m.CharField(max_length=100)
    order = m.CharField(max_length=80)
    group_key = m.CharField(max_length=64)
    entered = m.BooleanField(default=True)
    gross = m.DecimalField(max_digits=13, decimal_places=3)
    value = m.DecimalField(max_digits=17, decimal_places=3)
    details = m.JSONField()
    flags = m.JSONField(default=list)
    treatment = m.CharField(max_length=16)
    adjustment = m.CharField(max_length=300, blank=True)
    adjusted_by = m.ForeignKey(Membership, null=True, on_delete=P, related_name="+")
    state = m.CharField(max_length=16, default="ready")
    last_at = m.DateTimeField(null=True)
    reference = m.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["pk"]
        constraints = [
            m.UniqueConstraint(
                fields=["workspace", "jurisdiction", "identity"],
                condition=m.Q(entered=True),
                name="parcel_tracking_live",
            )
        ]
        indexes = [
            m.Index(fields=["workspace", "jurisdiction", "applicable_on", "group_key"]),
            m.Index(fields=["batch", "state"]),
        ]


class ParcelMessage(Record):
    batch = m.ForeignKey(ParcelBatch, on_delete=P, related_name="messages")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    identifier = m.CharField(max_length=120)
    evidence = m.CharField(max_length=300)
    original = m.TextField()
    sha256 = m.CharField(max_length=64)
    size = m.PositiveIntegerField()

    class Meta:
        ordering = ["-pk"]
        constraints = [
            m.UniqueConstraint(fields=["batch", "identifier"], name="parcel_message_identifier")
        ]


class ParcelResponse(Record):
    message = m.ForeignKey(ParcelMessage, on_delete=P, related_name="responses")
    parcel = m.ForeignKey(ParcelItem, on_delete=P, related_name="responses")
    kind = m.CharField(max_length=16)
    at = m.DateTimeField()
    reference = m.CharField(max_length=120)
    explanation = m.CharField(max_length=300, blank=True)
    previous = m.CharField(max_length=16)

    class Meta:
        ordering = ["-pk"]
        constraints = [
            m.UniqueConstraint(fields=["message", "parcel"], name="parcel_once_per_message")
        ]

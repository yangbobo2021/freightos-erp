# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One office's reviewed cutover from a former service provider."""

from django.db import models as m

from ..models import Charge, Customer, Membership, Numbered, Record


class OpeningBatch(Numbered):
    kind = m.CharField(max_length=16)
    system = m.CharField(max_length=100)
    cutoff = m.DateField()
    evidence = m.CharField(max_length=400)
    source_name = m.CharField(max_length=255)
    data = m.BinaryField()
    checksum = m.CharField(max_length=64)
    digest = m.CharField(max_length=64)
    summary = m.JSONField()
    controls = m.JSONField(default=dict)
    rows = m.JSONField()
    state = m.CharField(max_length=16, default="pending")
    preparer = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+")
    reviewer = m.ForeignKey(Membership, on_delete=m.PROTECT, null=True, related_name="+")
    comment = m.CharField(max_length=400, blank=True)
    decided_at = m.DateTimeField(null=True)

    class Meta(Numbered.Meta):
        indexes = [m.Index(fields=["workspace", "kind", "state", "cutoff"])]


class OpeningBalance(Record):
    """One historical invoice balance. Only the balance enters a new local charge."""

    batch = m.ForeignKey(OpeningBatch, on_delete=m.PROTECT, related_name="balances")
    row = m.PositiveIntegerField()
    external = m.CharField(max_length=120)
    source_key = m.CharField(max_length=64)
    job_reference = m.CharField(max_length=120, default="", blank=True)
    job_key = m.CharField(max_length=64, default="", blank=True)
    identity = m.CharField(max_length=64)
    customer = m.ForeignKey(Customer, on_delete=m.PROTECT)
    charge = m.OneToOneField(Charge, on_delete=m.PROTECT, null=True, related_name="opening_balance")
    direction = m.CharField(max_length=2)
    invoice = m.CharField(max_length=100)
    issued_on = m.DateField()
    due_on = m.DateField()
    currency = m.CharField(max_length=3)
    original = m.DecimalField(max_digits=17, decimal_places=3)
    settled = m.DecimalField(max_digits=17, decimal_places=3)
    credits = m.DecimalField(max_digits=17, decimal_places=3)
    balance = m.DecimalField(max_digits=17, decimal_places=3)
    active = m.BooleanField(default=True)
    held = m.BooleanField(default=False)

    class Meta:
        indexes = [m.Index(fields=["workspace", "job_key"])]
        constraints = [
            m.UniqueConstraint(fields=["batch", "row"], name="opening_original_row"),
            m.UniqueConstraint(
                fields=["workspace", "source_key"],
                condition=m.Q(active=True),
                name="opening_source_once",
            ),
            m.UniqueConstraint(
                fields=["workspace", "identity"],
                condition=m.Q(active=True),
                name="opening_invoice_once",
            ),
            m.CheckConstraint(
                condition=m.Q(balance__gt=0, settled__gte=0, credits__gte=0),
                name="opening_positive_balance",
            ),
            m.CheckConstraint(
                condition=m.Q(direction__in=("AR", "AP"), due_on__gte=m.F("issued_on")),
                name="opening_dates_and_side",
            ),
        ]


class OpeningReturn(Numbered):
    line = m.ForeignKey(OpeningBalance, on_delete=m.PROTECT, related_name="adjustments")
    charge_version = m.PositiveIntegerField()
    effective_on = m.DateField()
    reason = m.CharField(max_length=400)
    preparer = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+")
    reviewer = m.ForeignKey(Membership, on_delete=m.PROTECT, null=True, related_name="+")
    state = m.CharField(max_length=16, default="pending")
    comment = m.CharField(max_length=400, blank=True)
    decided_at = m.DateTimeField(null=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["line"], condition=m.Q(state="pending"), name="opening_one_pending_return"
            ),
        ]


class OpeningClaim(Record):
    """Historical identities stay claimed. Physical numbers are reserved until review."""

    batch = m.ForeignKey(OpeningBatch, on_delete=m.PROTECT, related_name="claims")
    sheet = m.CharField(max_length=16)
    row = m.PositiveIntegerField()
    kind = m.CharField(max_length=16)
    reference_digest = m.CharField(max_length=64)
    active = m.BooleanField(default=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["workspace", "kind", "reference_digest"],
                condition=m.Q(active=True),
                name="opening_claim_once",
            ),
            m.UniqueConstraint(
                fields=["batch", "sheet", "row", "kind"], name="opening_claim_place"
            ),
        ]


class OpeningOrigin(Record):
    batch = m.ForeignKey(OpeningBatch, on_delete=m.PROTECT, related_name="origins")
    row = m.PositiveIntegerField()
    external = m.CharField(max_length=120)
    opened_on = m.DateField()
    shipment = m.OneToOneField("ops.Shipment", on_delete=m.PROTECT, related_name="continuation")
    master = m.ForeignKey("ops.Consol", on_delete=m.PROTECT, null=True, related_name="+")
    followup = m.OneToOneField("ops.Task", on_delete=m.PROTECT, null=True, related_name="+")

    class Meta:
        constraints = [m.UniqueConstraint(fields=["batch", "row"], name="opening_origin_row")]
        indexes = [
            m.Index(fields=["workspace", "external"]),
            m.Index(fields=["workspace", "opened_on"]),
        ]

# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..models import Document, Membership, Numbered, Record, Shipment

P = m.PROTECT


class Certificate(Numbered):
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="trade_certificates")
    kind = m.CharField(max_length=20)
    applicant = m.CharField(max_length=180)
    authority = m.CharField(max_length=180)
    jurisdiction = m.CharField(max_length=2)
    country = m.CharField(max_length=2, blank=True)
    scheme = m.CharField(max_length=220)
    required_by = m.DateField()
    state = m.CharField(max_length=16, default="draft")
    revision = m.PositiveIntegerField(default=0)
    reference = m.CharField(max_length=140, blank=True)
    issued = m.DateField(null=True)
    effective = m.DateField(null=True)
    expires = m.DateField(null=True)
    signatory = m.CharField(max_length=180, blank=True)
    document = m.ForeignKey(Document, null=True, on_delete=P, related_name="certificates")
    file_version = m.PositiveIntegerField(null=True)
    confirmed = m.ForeignKey(Membership, null=True, on_delete=P)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "authority", "reference"],
                condition=~m.Q(reference=""),
                name="issued_certificate_once",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "expires"])]


class CertificateVersion(Record):
    catalogues = m.ManyToManyField("ops.CargoEdition", related_name="versions")
    source_document = m.ForeignKey(Document, on_delete=P, related_name="applications", null=True)
    certificate = m.ForeignKey(Certificate, on_delete=P, related_name="versions")
    revision = m.PositiveIntegerField()
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    facts = m.JSONField()
    items = m.JSONField()
    remarks = m.CharField(max_length=1000, blank=True)
    authority = m.CharField(max_length=300)
    reviewer = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    review = m.CharField(max_length=300, blank=True)
    requested = m.DateTimeField(null=True)
    request_ref = m.CharField(max_length=120, blank=True)
    receipt = m.CharField(max_length=300, blank=True)
    responded = m.DateTimeField(null=True)
    outcome = m.CharField(max_length=300, blank=True)
    recorded_by = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    decision = m.CharField(max_length=20, blank=True)
    response = m.JSONField(default=dict)
    validation = m.CharField(max_length=300, blank=True)
    withdrawal = m.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-revision"]
        constraints = [
            m.UniqueConstraint(fields=["certificate", "revision"], name="certificate_revision")
        ]


class Dossier(Numbered):
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="dossiers")
    state = m.CharField(max_length=16, default="collect")
    recipient = m.CharField(max_length=180)
    purpose = m.CharField(max_length=24)
    instruction = m.CharField(max_length=300)
    direction = m.CharField(max_length=10)
    due = m.DateField()
    gate = m.CharField(max_length=16)
    revision = m.PositiveIntegerField(default=0)
    medium = m.CharField(max_length=16)
    owner = m.ForeignKey(Membership, on_delete=P)

    class Meta(Numbered.Meta):
        indexes = [m.Index(fields=["workspace", "state", "due"])]


class Deliverable(Record):
    dossier = m.ForeignKey(Dossier, on_delete=P, related_name="items")
    kind = m.CharField(max_length=20)
    name = m.CharField(max_length=160)
    country = m.CharField(max_length=2, blank=True)
    originals = m.PositiveSmallIntegerField()
    copies = m.PositiveSmallIntegerField()
    document = m.ForeignKey(Document, null=True, on_delete=P, related_name="deliverables")
    certificate = m.ForeignKey(Certificate, null=True, on_delete=P, related_name="deliverables")
    state = m.CharField(max_length=16, default="missing")
    receipt = m.CharField(max_length=300, blank=True)
    received_at = m.DateTimeField(null=True)

    class Meta:
        ordering = ["pk"]
        constraints = [m.UniqueConstraint(fields=["dossier", "name"], name="dossier_named_item")]


class Handover(Record):
    dossier = m.ForeignKey(Dossier, on_delete=P, related_name="history")
    revision = m.PositiveIntegerField()
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    state = m.CharField(max_length=16, default="review")
    evidence = m.CharField(max_length=300)
    snapshot = m.JSONField()
    reviewer = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    review = m.CharField(max_length=300, blank=True)
    at = m.DateTimeField(null=True)
    tracking = m.CharField(max_length=120, blank=True)
    transmission = m.CharField(max_length=300, blank=True)
    receipts = m.JSONField(default=list)

    class Meta:
        ordering = ["-revision"]
        constraints = [
            m.UniqueConstraint(fields=["dossier", "revision"], name="dossier_handover_revision")
        ]

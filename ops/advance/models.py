# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..controls.models import Reviewed
from ..models import Consol, Membership, Numbered, Record, Shipment

P = m.PROTECT


class AdvancePolicy(Reviewed):
    code = m.CharField(max_length=40)
    edition = m.CharField(max_length=60)
    scheme = m.CharField(max_length=16)
    jurisdiction = m.CharField(max_length=2)
    mode = m.CharField(max_length=12)
    flow = m.CharField(max_length=8)
    authority = m.CharField(max_length=140)
    source = m.CharField(max_length=500)
    stage = m.CharField(max_length=12)
    reporting = m.CharField(max_length=10)
    zone = m.CharField(max_length=64)
    lead = m.PositiveIntegerField()
    mandatory = m.BooleanField(default=False)
    valid_from = m.DateField()
    valid_until = m.DateField()
    require_hs = m.BooleanField(default=False)
    require_address = m.BooleanField(default=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "code", "edition"], name="advance_rule_edition"
            ),
            m.UniqueConstraint(
                fields=["workspace", "code"],
                condition=m.Q(state="active"),
                name="advance_rule_active",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "mode", "state", "jurisdiction"])]


class CargoReport(Numbered):
    consol = m.ForeignKey(Consol, on_delete=P, related_name="advance_reports")
    policy = m.ForeignKey(AdvancePolicy, on_delete=P, related_name="reports")
    state = m.CharField(max_length=20, default="draft")
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    editor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    edition = m.PositiveIntegerField(default=0)
    filer = m.CharField(max_length=160)
    identifier = m.CharField(max_length=80)
    reference = m.CharField(max_length=120)
    office = m.CharField(max_length=80)
    scheduled = m.DateTimeField()
    cutoff = m.DateTimeField()
    packages = m.PositiveIntegerField()
    gross = m.DecimalField(max_digits=13, decimal_places=3)
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)
    proposal = m.JSONField(default=dict)
    correction = m.CharField(max_length=300, blank=True)
    confirmed_by = m.ForeignKey(Membership, null=True, on_delete=P, related_name="+")
    permitted_at = m.DateTimeField(null=True)
    confirmation = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["consol", "policy"],
                condition=~m.Q(state="void"),
                name="one_master_per_policy",
            ),
            m.UniqueConstraint(
                fields=["workspace", "reference"],
                condition=~m.Q(state="void"),
                name="cargo_report_ref",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "cutoff"])]


class ReportHouse(Record):
    report = m.ForeignKey(CargoReport, on_delete=P, related_name="houses")
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="report_houses")
    reference = m.CharField(max_length=100)
    filer = m.CharField(max_length=160)
    identifier = m.CharField(max_length=80)
    link_key = m.CharField(max_length=120, blank=True)
    shipper_address = m.CharField(max_length=280, blank=True)
    consignee_address = m.CharField(max_length=280, blank=True)
    party = m.CharField(max_length=160, blank=True)

    class Meta:
        ordering = ["pk"]
        constraints = [
            m.UniqueConstraint(fields=["report", "shipment"], name="report_shipment_once"),
            m.UniqueConstraint(fields=["report", "reference"], name="report_house_reference"),
        ]


class ReportEdition(Record):
    report = m.ForeignKey(CargoReport, on_delete=P, related_name="versions")
    edition = m.PositiveIntegerField()
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    reviewer = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    reviewed_at = m.DateTimeField(null=True)
    decision = m.CharField(max_length=300, blank=True)
    evidence = m.CharField(max_length=300)
    state = m.CharField(max_length=20, default="review")
    confirmation = m.JSONField(default=list)
    payload = m.JSONField()
    digest = m.CharField(max_length=64)
    reason = m.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-edition"]
        constraints = [
            m.UniqueConstraint(fields=["report", "edition"], name="report_revision_once")
        ]


class ReportPart(Record):
    revision = m.ForeignKey(ReportEdition, on_delete=P, related_name="parts")
    scope = m.CharField(max_length=12)
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="advance_parts", null=True)
    bill = m.CharField(max_length=100)
    filer = m.CharField(max_length=160)
    identifier = m.CharField(max_length=80)
    state = m.CharField(max_length=20, default="ready")
    reference = m.CharField(max_length=120, blank=True)
    sent = m.DateTimeField(null=True)
    accepted = m.DateTimeField(null=True)

    class Meta:
        ordering = ["pk"]
        constraints = [
            m.UniqueConstraint(fields=["revision", "scope", "bill"], name="report_scope_bill")
        ]


class ReportAction(Record):
    part = m.ForeignKey(ReportPart, on_delete=P, related_name="history")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    message = m.CharField(max_length=140)
    at = m.DateTimeField()
    kind = m.CharField(max_length=20)
    reference = m.CharField(max_length=120, blank=True)
    evidence = m.CharField(max_length=300)
    explanation = m.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["pk"]
        constraints = [m.UniqueConstraint(fields=["part", "message"], name="report_part_message")]

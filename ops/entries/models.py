# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..dossiers.models import Certificate
from ..models import CargoLine, Document, Membership, Numbered, Record, Shipment
from ..tariff.models import CodeBinding

P = m.PROTECT


class Entry(Numbered):
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="entries")
    jurisdiction = m.CharField(max_length=2)
    flow = m.CharField(max_length=12)
    state = m.CharField(max_length=20, default="draft")
    revision = m.PositiveIntegerField(default=0)
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    editor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    procedure = m.CharField(max_length=32)
    kind = m.CharField(max_length=16)
    office = m.CharField(max_length=40)
    declarant = m.CharField(max_length=160)
    declarant_id_code = m.CharField(max_length=80)
    party = m.CharField(max_length=180)
    party_id_code = m.CharField(max_length=80)
    representation = m.CharField(max_length=16)
    incoterm = m.CharField(max_length=3)
    named_place = m.CharField(max_length=160)
    transport = m.CharField(max_length=120)
    previous = m.CharField(max_length=160, blank=True)
    applicable_on = m.DateField()
    due = m.DateField()
    partial = m.BooleanField(default=False)
    evidence = m.CharField(max_length=300)
    change_reason = m.CharField(max_length=300, blank=True)
    authority_ref = m.CharField(max_length=120, blank=True)
    released_at = m.DateTimeField(null=True)
    cleared_at = m.DateTimeField(null=True)

    class Meta(Numbered.Meta):
        indexes = [
            m.Index(fields=["workspace", "jurisdiction", "flow", "state"]),
            m.Index(fields=["shipment", "flow", "state"]),
        ]
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "jurisdiction", "authority_ref"],
                condition=~m.Q(authority_ref=""),
                name="entry_authority_reference",
            ),
        ]


class TradeInvoice(Record):
    entry = m.ForeignKey(Entry, on_delete=P, related_name="invoices")
    document = m.ForeignKey(Document, on_delete=P, related_name="customs_invoices")
    file_version = m.PositiveIntegerField()
    reference = m.CharField(max_length=100)
    issued = m.DateField()
    currency = m.CharField(max_length=3)
    total = m.DecimalField(max_digits=17, decimal_places=3)
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)
    proposal = m.JSONField(default=dict)
    correction = m.CharField(max_length=300, blank=True)
    replaced = m.ForeignKey("self", on_delete=P, null=True, related_name="successors")
    void_reason = m.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["pk"]
        constraints = [
            m.UniqueConstraint(
                fields=["entry", "reference"],
                condition=m.Q(void_reason=""),
                name="once_entry_invoice",
            ),
            m.UniqueConstraint(
                fields=["entry", "document"],
                condition=m.Q(void_reason=""),
                name="once_entry_document",
            ),
        ]


class EntryItem(Record):
    invoice = m.ForeignKey(TradeInvoice, on_delete=P, related_name="items")
    position = m.PositiveIntegerField()
    cargo = m.ForeignKey(CargoLine, on_delete=P, related_name="declared_items")
    binding = m.ForeignKey(CodeBinding, on_delete=P, related_name="declared_items")
    description = m.CharField(max_length=240)
    quantity = m.DecimalField(max_digits=14, decimal_places=3)
    unit = m.CharField(max_length=12)
    price = m.DecimalField(max_digits=17, decimal_places=3)
    packages = m.PositiveIntegerField()
    net = m.DecimalField(max_digits=13, decimal_places=3)
    gross = m.DecimalField(max_digits=13, decimal_places=3)
    procedure = m.CharField(max_length=32, blank=True)
    additional = m.CharField(max_length=180, blank=True)
    method = m.CharField(max_length=20)
    valuation = m.CharField(max_length=300, blank=True)
    preference = m.CharField(max_length=40, blank=True)
    origin_proof = m.ForeignKey(Certificate, on_delete=P, related_name="origin_items", null=True)
    permit = m.ForeignKey(Certificate, on_delete=P, related_name="permitted_items", null=True)

    class Meta:
        ordering = ["position"]
        constraints = [
            m.UniqueConstraint(fields=["invoice", "position"], name="entry_invoice_row"),
            m.CheckConstraint(
                condition=m.Q(net__gt=0)
                & m.Q(gross__gte=m.F("net"))
                & m.Q(quantity__gt=0)
                & m.Q(price__gt=0),
                name="entry_valid_quantities",
            ),
        ]


class EntryRevision(Record):
    entry = m.ForeignKey(Entry, on_delete=P, related_name="versions")
    revision = m.PositiveIntegerField()
    status = m.CharField(max_length=20, default="review")
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)
    payload = m.JSONField()
    digest = m.CharField(max_length=64)
    reviewer = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    review = m.CharField(max_length=300, blank=True)
    reviewed_at = m.DateTimeField(null=True)
    end_reason = m.CharField(max_length=300, blank=True)
    prior_ref = m.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["-revision"]
        constraints = [
            m.UniqueConstraint(fields=["entry", "revision"], name="one_customs_revision")
        ]

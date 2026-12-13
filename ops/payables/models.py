# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..billing.models import FreightBill
from ..models import Membership, Numbered, Record


class SupplierPacket(Numbered):
    filename = m.CharField(max_length=200)
    mime = m.CharField(max_length=100)
    data = m.BinaryField()
    text = m.TextField(blank=True)
    checksum = m.CharField(max_length=64)
    actor = m.ForeignKey(Membership, on_delete=m.PROTECT)
    archived_reason = m.CharField(max_length=300, blank=True)
    method = m.CharField(max_length=16)
    scanned = m.TextField(blank=True)
    extracted = m.JSONField()

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "checksum"], name="ap_document_once"),
        ]


class SupplierLink(Record):
    source = m.ForeignKey(SupplierPacket, on_delete=m.PROTECT, related_name="results")
    bill = m.OneToOneField(FreightBill, on_delete=m.PROTECT, related_name="supplier_link")
    actor = m.ForeignKey(Membership, on_delete=m.PROTECT)
    method = m.CharField(max_length=16)
    proposal = m.JSONField()
    checked = m.JSONField()
    assignments = m.JSONField()
    evidence = m.CharField(max_length=300)

    class Meta:
        ordering = ["-id"]

# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..models import Enquiry, Membership, Numbered, Quote, Record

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


class SupplierBid(Numbered):
    """One response to one supplier request, scoped to the checked cargo."""

    enquiry = m.ForeignKey(Enquiry, on_delete=P, related_name="bids")
    edition = m.PositiveIntegerField()
    cargo = m.JSONField()
    party = m.JSONField(default=dict)
    supplier = m.CharField(max_length=100)
    service = m.CharField(max_length=200)
    requester = m.ForeignKey(Membership, on_delete=P, related_name="+")
    channel = m.CharField(max_length=20)
    request_proof = m.CharField(max_length=600)
    due_at = m.DateTimeField()
    status = m.CharField(max_length=16, default="pending")
    response_proof = m.CharField(max_length=600, blank=True)
    responded_at = m.DateTimeField(null=True)
    received_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    terms = m.JSONField(default=dict)
    withdrawn = m.CharField(max_length=600, blank=True)

    class Meta(Numbered.Meta):
        indexes = [m.Index(fields=["workspace", "enquiry", "status"])]
        constraints = [
            *Numbered.Meta.constraints,
            m.CheckConstraint(
                name="rfq_supplier_state",
                condition=(
                    m.Q(status="pending", responded_at=None, received_by=None)
                    | m.Q(
                        status__in=["priced", "declined"],
                        responded_at__isnull=False,
                        received_by__isnull=False,
                    )
                    | (m.Q(status="withdrawn") & ~m.Q(withdrawn=""))
                ),
            ),
        ]


class BidSelection(Record):
    bid = m.ForeignKey(SupplierBid, on_delete=P, related_name="selections")
    quote = m.OneToOneField(Quote, on_delete=P, related_name="selection")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    reason = m.CharField(max_length=600)
    procurement = m.JSONField()


class BidDocument(Record):
    bid = m.ForeignKey(SupplierBid, on_delete=P, related_name="documents")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    filename = m.CharField(max_length=200)
    mime = m.CharField(max_length=120)
    checksum = m.CharField(max_length=64)
    data = m.BinaryField()

    class Meta:
        constraints = [m.UniqueConstraint(fields=["bid", "checksum"], name="rfq_bid_unique_file")]

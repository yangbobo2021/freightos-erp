# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..models import Consol, Customer, Membership, Numbered, Record, Shipment

P = m.PROTECT
LIVE = ("draft", "requested", "change", "confirmed", "cancelling", "moving", "received")
RELEASED = ("cancelled", "rejected")


def tonnes(**kw):
    return m.DecimalField(max_digits=16, decimal_places=3, **kw)


class Booking(Numbered):
    consol = m.ForeignKey(Consol, on_delete=P, related_name="sea_bookings")
    customer = m.ForeignKey(Customer, on_delete=P, null=True, related_name="sea_bookings")
    partner = m.ForeignKey(Customer, on_delete=P, null=True, related_name="agency_bookings")
    relation = m.CharField(max_length=16)
    service = m.CharField(max_length=16)
    equipment = m.CharField(max_length=8)
    slots = m.PositiveIntegerField()
    max_weight = tonnes()
    max_volume = tonnes()
    category = m.CharField(max_length=16)
    shipper = m.CharField(max_length=180)
    consignee = m.CharField(max_length=180)
    service_ref = m.CharField(max_length=120)
    state = m.CharField(max_length=16, default="draft")
    revision = m.PositiveIntegerField(default=0)
    carrier_ref = m.CharField(max_length=80, blank=True)
    response = m.CharField(max_length=300, blank=True)
    responded_at = m.DateTimeField(null=True)
    notes = m.CharField(max_length=1000, blank=True)
    terms = m.CharField(max_length=300)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["consol"], condition=~m.Q(state__in=RELEASED), name="one_sea_booking"
            ),
            m.UniqueConstraint(fields=["workspace", "service_ref"], name="sea_booking_reference"),
            m.CheckConstraint(
                condition=m.Q(max_weight__gt=0, max_volume__gt=0, slots__gt=0),
                name="sea_positive_capacity",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "responded_at"])]


class SeaPart(Record):
    booking = m.ForeignKey(Booking, on_delete=P, related_name="parts")
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="sea_parts")
    active = m.BooleanField(default=True)
    linked = m.BooleanField(default=False)
    previous_ref = m.CharField(max_length=80, blank=True)
    party_ref = m.CharField(max_length=120, blank=True)
    notes = m.CharField(max_length=300)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["shipment"], condition=m.Q(active=True), name="one_active_sea_part"
            )
        ]


class CarrierRequest(Record):
    booking = m.ForeignKey(Booking, on_delete=P, related_name="requests")
    kind = m.CharField(max_length=16)
    seq = m.PositiveIntegerField()
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    at = m.DateTimeField()
    evidence = m.CharField(max_length=300)
    snapshot = m.JSONField()
    reply = m.CharField(max_length=16, default="pending")
    reply_time = m.DateTimeField(null=True)
    reference = m.CharField(max_length=80, blank=True)
    response = m.CharField(max_length=300, blank=True)
    replied_by = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")

    class Meta:
        ordering = ["-seq"]
        constraints = [
            m.UniqueConstraint(fields=["booking", "seq"], name="sea_request_seq"),
            m.UniqueConstraint(
                fields=["booking"], condition=m.Q(reply="pending"), name="one_pending_sea_response"
            ),
        ]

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
    partner_space = m.BooleanField(default=False)
    max_weight = tonnes(null=True)
    max_volume = tonnes(null=True)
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
                condition=m.Q(slots__gt=0)
                & (
                    m.Q(partner_space=True, max_weight=None, max_volume=None)
                    | m.Q(
                        partner_space=False,
                        max_weight__isnull=False,
                        max_volume__isnull=False,
                        max_weight__gt=0,
                        max_volume__gt=0,
                    )
                ),
                name="sea_positive_capacity",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "responded_at"])]


class VoyageEvent(Record):
    booking = m.ForeignKey(Booking, on_delete=P, related_name="voyage_events")
    stage = m.CharField(max_length=16)
    at = m.DateTimeField()
    vessel = m.CharField(max_length=100)
    voyage = m.CharField(max_length=40)
    port = m.CharField(max_length=5)
    evidence = m.CharField(max_length=300)
    source = m.CharField(max_length=150)
    shipments = m.JSONField()
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["booking", "stage"], name="one_sea_voyage_event"),
            m.CheckConstraint(
                condition=m.Q(stage__in=("departed", "arrived")), name="sea_voyage_event_types"
            ),
        ]


class OceanAdvice(Record):
    booking = m.OneToOneField(Booking, on_delete=P, related_name="advice")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    at = m.DateTimeField()
    received = m.DateTimeField()
    confirmation = m.CharField(max_length=300)
    snapshot = m.JSONField()
    checksum = m.CharField(max_length=64)
    kind = m.CharField(max_length=8)
    source = m.BinaryField()
    rows = m.JSONField()
    evidence = m.CharField(max_length=300)
    withdrawn = m.CharField(max_length=300, blank=True)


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
    submitted_via = m.CharField(max_length=12, default="unknown")
    replied_via = m.CharField(max_length=12, default="unknown")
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


class SeaUnit(Numbered):
    booking = m.ForeignKey(Booking, on_delete=P, related_name="units")
    part = m.ForeignKey(SeaPart, on_delete=P, null=True, related_name="units")
    container = m.ForeignKey("Container", on_delete=P, null=True, related_name="unit_records")
    created_box = m.BooleanField(default=False)
    code = m.CharField(max_length=32)
    seal = m.CharField(max_length=40, blank=True)
    advised_equipment = m.CharField(max_length=8, blank=True)
    tare = tonnes(null=True)
    gross_limit = tonnes(null=True)
    cube_limit = tonnes(null=True)
    extras = tonnes(default=0)
    state = m.CharField(max_length=16, default="open")
    receipt = m.CharField(max_length=300)

    @property
    def equipment(self):
        return self.advised_equipment or self.booking.equipment

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "code"],
                condition=~m.Q(state__in=["returned", "void"]),
                name="one_active_sea_unit",
            ),
            m.CheckConstraint(
                condition=(
                    (~m.Q(advised_equipment="") & m.Q(tare=None, gross_limit=None, cube_limit=None))
                    | m.Q(
                        advised_equipment="",
                        tare__isnull=False,
                        gross_limit__isnull=False,
                        cube_limit__isnull=False,
                        tare__gte=0,
                        gross_limit__gt=m.F("tare"),
                        cube_limit__gt=0,
                    )
                ),
                name="sea_unit_limits",
            ),
        ]
        indexes = [m.Index(fields=["booking", "state"])]


class Stuffing(Record):
    unit = m.ForeignKey(SeaUnit, on_delete=P, related_name="contents")
    part = m.ForeignKey(SeaPart, on_delete=P, related_name="loads")
    line = m.ForeignKey("CargoLine", on_delete=P, null=True, related_name="loads")
    packages = m.PositiveIntegerField()
    weight = tonnes()
    volume = tonnes()
    marks = m.CharField(max_length=160, blank=True)
    actor = m.ForeignKey(Membership, on_delete=P)
    at = m.DateTimeField()
    receipt = m.CharField(max_length=300)
    voided = m.CharField(max_length=300, blank=True)
    received = m.PositiveIntegerField(null=True)
    damaged = m.PositiveIntegerField(null=True)
    discharge = m.CharField(max_length=180, blank=True)

    class Meta:
        constraints = [
            m.CheckConstraint(
                condition=m.Q(packages__gt=0, weight__gt=0, volume__gte=0),
                name="sea_content_positive",
            )
        ]
        indexes = [m.Index(fields=["part", "line", "voided"])]


class GrossMass(Record):
    unit = m.ForeignKey(SeaUnit, on_delete=P, related_name="masses")
    revision = m.PositiveIntegerField()
    method = m.CharField(max_length=12)
    kg = tonnes()
    expected = tonnes()
    measured = m.DateTimeField()
    shipper = m.CharField(max_length=180)
    signed_by = m.CharField(max_length=120)
    provider = m.CharField(max_length=140)
    basis = m.CharField(max_length=300)
    authorization = m.CharField(max_length=180)
    variance = m.CharField(max_length=300, blank=True)
    status = m.CharField(max_length=16, default="verified")
    by = m.ForeignKey(Membership, on_delete=P, related_name="+")
    reviewed = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    assessment = m.CharField(max_length=300, blank=True)
    reviewed_at = m.DateTimeField(null=True)
    carrier_ref = m.CharField(max_length=180, blank=True)
    terminal_ref = m.CharField(max_length=180, blank=True)
    carrier_at = m.DateTimeField(null=True)
    terminal_at = m.DateTimeField(null=True)
    correction = m.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["unit", "revision"], name="one_gross_version"),
            m.UniqueConstraint(
                fields=["unit"], condition=~m.Q(status="void"), name="one_live_gross"
            ),
        ]


class SeaEvent(Record):
    unit = m.ForeignKey(SeaUnit, on_delete=P, related_name="events")
    stage = m.CharField(max_length=20)
    at = m.DateTimeField()
    station = m.CharField(max_length=120, blank=True)
    evidence = m.CharField(max_length=300)
    actor = m.ForeignKey(Membership, on_delete=P)
    detail = m.JSONField(default=dict)

    class Meta:
        ordering = ["at", "pk"]
        indexes = [m.Index(fields=["unit", "at"])]


class SeaClaim(Numbered):
    item = m.OneToOneField(Stuffing, on_delete=P, related_name="claim")
    task = m.OneToOneField("Task", on_delete=P)
    at = m.DateTimeField()
    state = m.CharField(max_length=16, default="open")
    recovered = m.PositiveIntegerField(default=0)
    closed_at = m.DateTimeField(null=True)
    outcome = m.CharField(max_length=300, blank=True)
    by = m.ForeignKey(Membership, on_delete=P, null=True)


class OceanBill(Numbered):
    booking = m.ForeignKey(Booking, on_delete=P, related_name="bills")
    part = m.OneToOneField(SeaPart, on_delete=P, related_name="bill", null=True)
    reference = m.CharField(max_length=48)
    revision = m.PositiveIntegerField(default=0)
    kind = m.CharField(max_length=16)
    state = m.CharField(max_length=16, default="draft")
    issuer = m.CharField(max_length=180)
    provider = m.CharField(max_length=140, blank=True)
    original_count = m.PositiveSmallIntegerField(default=0)
    holder = m.CharField(max_length=180, blank=True)
    recipient = m.CharField(max_length=180, blank=True)
    delivery_order = m.CharField(max_length=120, blank=True)
    valid_until = m.DateTimeField(null=True)
    released_at = m.DateTimeField(null=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["booking"], condition=m.Q(part=None), name="one_sea_master_bill"
            ),
            m.UniqueConstraint(fields=["booking", "reference"], name="sea_bill_ref"),
        ]
        indexes = [m.Index(fields=["workspace", "state", "valid_until"])]


class Instructions(Record):
    bill = m.ForeignKey(OceanBill, on_delete=P, related_name="instructions")
    revision = m.PositiveIntegerField()
    author = m.ForeignKey(Membership, on_delete=P)
    basis = m.JSONField()
    terms = m.JSONField()
    evidence = m.CharField(max_length=300)
    checksum = m.CharField(max_length=64)

    class Meta:
        ordering = ["-revision"]
        constraints = [
            m.UniqueConstraint(fields=["bill", "revision"], name="bill_instruction_revision")
        ]


class BillEntry(Record):
    bill = m.ForeignKey(OceanBill, on_delete=P, related_name="entries")
    revision = m.PositiveIntegerField()
    event = m.CharField(max_length=20)
    actor = m.ForeignKey(Membership, on_delete=P)
    at = m.DateTimeField()
    evidence = m.CharField(max_length=300)
    source = m.CharField(max_length=180)
    reference = m.CharField(max_length=120)
    detail = m.JSONField(default=dict)

    class Meta:
        ordering = ["at", "pk"]
        constraints = [
            m.UniqueConstraint(
                fields=["workspace", "source", "reference"],
                condition=m.Q(event="issue"),
                name="issuing_receipt_once",
            )
        ]
        indexes = [m.Index(fields=["bill", "at"])]

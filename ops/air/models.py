# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..models import Consol, Membership, Numbered, Record, Shipment, Task

P = m.PROTECT


class Waybill(Record):
    code = m.CharField(max_length=12)
    carrier = m.CharField(max_length=100)
    supply = m.CharField(max_length=160)
    state = m.CharField(max_length=12, default="available")
    consol = m.ForeignKey(Consol, on_delete=P, null=True, related_name="waybills")
    issued_at = m.DateTimeField(null=True)
    issued_by = m.ForeignKey(Membership, on_delete=P, null=True)
    evidence = m.CharField(max_length=300, blank=True)
    cancelled = m.CharField(max_length=300, blank=True)
    external = m.BooleanField(default=False)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["workspace", "code"], name="waybill_key"),
            m.UniqueConstraint(
                fields=["consol"], condition=m.Q(state="issued"), name="one_active_awb"
            ),
        ]


class FreightAmount(m.Model):
    pieces = m.PositiveIntegerField()
    weight = m.DecimalField(max_digits=13, decimal_places=3)
    volume = m.DecimalField(max_digits=13, decimal_places=3)

    class Meta:
        abstract = True


class AirFile(Numbered, FreightAmount):
    consol = m.ForeignKey(Consol, on_delete=P, related_name="airfiles")
    waybill = m.ForeignKey(Waybill, on_delete=P)
    origin_agent = m.CharField(max_length=160)
    destination_agent = m.CharField(max_length=160)
    product = m.CharField(max_length=60, blank=True)
    prealert = m.CharField(max_length=160)
    state = m.CharField(max_length=16, default="open")
    evidence = m.CharField(max_length=300, blank=True)
    received = m.DateTimeField(null=True)
    instructions = m.TextField(max_length=1000, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["consol"], condition=~m.Q(state="cancelled"), name="active_airfile"
            ),
        ]


class House(Record, FreightAmount):
    file = m.ForeignKey(AirFile, on_delete=P, related_name="houses")
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="airhouses")
    label = m.CharField(max_length=48)
    released_at = m.DateTimeField(null=True)
    release_to = m.CharField(max_length=180, blank=True)
    receipt = m.CharField(max_length=300, blank=True)
    reviewed_at = m.DateTimeField(null=True)
    credential = m.ForeignKey("AirCredential", on_delete=P, null=True)
    shared_receipt = m.CharField(max_length=300, blank=True)
    review = m.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["file", "shipment"], name="job_in_airfile"),
            m.UniqueConstraint(fields=["file", "label"], name="unique_airhouse"),
        ]


class Flight(Numbered, FreightAmount):
    inventory = m.BooleanField(default=True)
    code = m.CharField(max_length=16)
    carrier = m.CharField(max_length=100)
    aircraft = m.CharField(max_length=60)
    origin = m.CharField(max_length=5)
    destination = m.CharField(max_length=5)
    depart = m.DateTimeField()
    arrive = m.DateTimeField()
    cutoff = m.DateTimeField(null=True)
    state = m.CharField(max_length=16, default="scheduled")
    reference = m.CharField(max_length=160)
    terminal = m.CharField(max_length=120, blank=True)
    change = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.CheckConstraint(
                condition=m.Q(inventory=True, cutoff__isnull=False)
                | m.Q(inventory=False, pieces=0, weight=0, volume=0),
                name="flight_inventory_or_tracking",
            ),
            m.UniqueConstraint(
                fields=["workspace", "code", "origin", "depart"], name="flight_occurrence"
            ),
            m.CheckConstraint(
                condition=m.Q(arrive__gt=m.F("depart")) & m.Q(cutoff__lte=m.F("depart")),
                name="flight_clock",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "origin", "depart"])]


class AirBooking(Numbered, FreightAmount):
    file = m.ForeignKey(AirFile, on_delete=P, related_name="bookings")
    state = m.CharField(max_length=16, default="requested")
    request_ref = m.CharField(max_length=160)
    confirmation = m.CharField(max_length=300, blank=True)
    min_transfer = m.PositiveIntegerField()
    applied_at = m.DateTimeField(null=True)
    answered_at = m.DateTimeField(null=True)
    first_plan = m.JSONField(default=list)
    review = m.BooleanField(default=False)
    reason = m.CharField(max_length=300, blank=True)
    owner = m.ForeignKey(Membership, on_delete=P)
    history = m.JSONField(default=list)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "request_ref"], name="air_request_ref"),
            m.CheckConstraint(
                condition=m.Q(applied_at__isnull=True)
                | m.Q(answered_at__isnull=True)
                | m.Q(answered_at__gte=m.F("applied_at")),
                name="air_reply_clock",
            ),
            m.CheckConstraint(
                condition=m.Q(answered_at__isnull=True)
                | ~m.Q(confirmation="")
                | m.Q(state="rejected"),
                name="air_reply_result",
            ),
        ]
        indexes = [
            m.Index(fields=["workspace", "applied_at"]),
            m.Index(fields=["workspace", "answered_at"]),
        ]


class AirLoad(Record, FreightAmount):
    booking = m.ForeignKey(AirBooking, on_delete=P, related_name="loads")
    house = m.ForeignKey(House, on_delete=P, related_name="loads")

    class Meta:
        constraints = [m.UniqueConstraint(fields=["booking", "house"], name="house_per_booking")]


class Hop(Record):
    partner = m.BooleanField(default=False)
    booking = m.ForeignKey(AirBooking, on_delete=P, related_name="hops")
    flight = m.ForeignKey(Flight, on_delete=P, related_name="hops")
    sequence = m.PositiveSmallIntegerField()
    active = m.BooleanField(default=True)
    state = m.CharField(max_length=16, default="planned")
    accepted = m.DateTimeField(null=True)
    acceptance = m.CharField(max_length=300, blank=True)
    depart = m.DateTimeField(null=True)
    lift = m.CharField(max_length=300, blank=True)
    arrive = m.DateTimeField(null=True)
    receipt = m.CharField(max_length=300, blank=True)
    tallies = m.JSONField(default=list)
    resolution = m.CharField(max_length=300, blank=True)
    retired = m.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["booking", "sequence"], condition=m.Q(active=True), name="active_air_leg"
            ),
            m.UniqueConstraint(
                fields=["booking", "flight"], condition=m.Q(active=True), name="air_leg_flight"
            ),
        ]


class GroundReceipt(Record):
    hop = m.ForeignKey(Hop, on_delete=P, related_name="ground_receipts")
    agent = m.CharField(max_length=180)
    reference = m.CharField(max_length=300)
    accepted = m.DateTimeField()
    tallies = m.JSONField()
    withdrawn = m.DateTimeField(null=True)
    reversal = m.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["hop"], condition=m.Q(withdrawn__isnull=True), name="one_live_air_receipt"
            )
        ]


class ULD(Numbered):
    flight = m.ForeignKey(Flight, on_delete=P, related_name="units")
    code = m.CharField(max_length=16)
    owner = m.CharField(max_length=100)
    state = m.CharField(max_length=16, default="open")
    tare = m.DecimalField(max_digits=13, decimal_places=3)
    gross_limit = m.DecimalField(max_digits=13, decimal_places=3)
    cube_limit = m.DecimalField(max_digits=13, decimal_places=3)
    seal = m.CharField(max_length=160, blank=True)
    return_receipt = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["flight", "code"], name="uld_in_flight"),
        ]


class Packing(Record, FreightAmount):
    hop = m.ForeignKey(Hop, on_delete=P, related_name="packing")
    load = m.ForeignKey(AirLoad, on_delete=P, related_name="packing")
    unit = m.ForeignKey(ULD, on_delete=P, null=True, related_name="packing")
    receipt = m.CharField(max_length=160)
    active = m.BooleanField(default=True)


class AirIncident(Numbered):
    hop = m.ForeignKey(Hop, on_delete=P, related_name="incidents")
    house = m.ForeignKey(House, on_delete=P, related_name="incidents")
    kind = m.CharField(max_length=16)
    occurred = m.DateTimeField()
    pieces = m.PositiveIntegerField()
    report = m.CharField(max_length=300)
    task = m.ForeignKey(Task, on_delete=P)
    state = m.CharField(max_length=16, default="open")
    recovered = m.PositiveIntegerField(default=0)
    recovery = m.ForeignKey(AirBooking, on_delete=P, null=True, related_name="recoveries")
    missing = m.JSONField(default=dict)
    history = m.JSONField(default=list)
    resolution = m.CharField(max_length=300, blank=True)


class AirCredential(Numbered):
    customer = m.ForeignKey("ops.Customer", on_delete=P)
    shipper = m.CharField(max_length=180)
    issuer = m.CharField(max_length=120)
    reference = m.CharField(max_length=120)
    origin = m.CharField(max_length=5, blank=True)
    valid_from = m.DateField()
    valid_until = m.DateField()
    state = m.CharField(max_length=16, default="pending")
    reviewer = m.ForeignKey(Membership, on_delete=P, null=True)
    evidence = m.CharField(max_length=300, blank=True)
    withdrawn = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "issuer", "reference"], name="credential_key"),
        ]


class AirAdvice(Record):
    file = m.OneToOneField(AirFile, on_delete=P, related_name="advice")
    booking = m.OneToOneField(AirBooking, on_delete=P, related_name="advice")
    actor = m.ForeignKey(Membership, on_delete=P)
    checksum = m.CharField(max_length=64)
    kind = m.CharField(max_length=5)
    source = m.BinaryField()
    rows = m.JSONField()
    evidence = m.CharField(max_length=300)
    route = m.JSONField()


class AirRecovery(Numbered):
    """Original reviewed choices and the subset confirmed together."""

    flight = m.ForeignKey(Flight, on_delete=P, related_name="recoveries")
    actor = m.ForeignKey(Membership, on_delete=P)
    proposal = m.JSONField()
    decisions = m.JSONField()
    digest = m.CharField(max_length=64)

    class Meta(Numbered.Meta):
        indexes = [m.Index(fields=["workspace", "flight", "-id"])]


class AirChargeCheck(Numbered):
    """A dated comparison for a single waybill and side. Existing entries stay readable."""

    file = m.ForeignKey(AirFile, on_delete=P, related_name="checks")
    house = m.ForeignKey(House, on_delete=P, related_name="checks", null=True)
    side = m.CharField(max_length=2)
    scope = m.CharField(max_length=24)
    edition = m.PositiveIntegerField()
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)
    explanation = m.CharField(max_length=600, blank=True)
    basis = m.JSONField()
    terms = m.JSONField()
    result = m.JSONField()
    paper = m.JSONField()
    digest = m.CharField(max_length=64)
    withdrawn_at = m.DateTimeField(null=True)
    withdrawn_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    withdrawal = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["file", "scope", "edition"], name="air_charge_edition"),
        ]


class AirDisclosure(Numbered):
    """One approved distribution to one recipient. Earlier versions remain immutable."""

    house = m.ForeignKey(House, on_delete=P, related_name="disclosures")
    credential = m.ForeignKey(AirCredential, on_delete=P, related_name="disclosures")
    original = m.ForeignKey("Document", on_delete=P, related_name="disclosures")
    prior = m.OneToOneField("self", on_delete=P, null=True, related_name="replacement")
    edition = m.PositiveIntegerField()
    recipient = m.CharField(max_length=160)
    identity = m.CharField(max_length=64)
    channel = m.CharField(max_length=120)
    deadline = m.DateField()
    gate = m.CharField(max_length=16)
    authority = m.CharField(max_length=300)
    basis = m.JSONField()
    details = m.JSONField()
    graph = m.JSONField()
    checksum = m.CharField(max_length=64)
    state = m.CharField(max_length=16, default="review")
    active = m.BooleanField(default=True)
    prepared = m.ForeignKey(Membership, on_delete=P, related_name="+")
    reviewer = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    reviewed_at = m.DateTimeField(null=True)
    review = m.CharField(max_length=300, blank=True)
    sent = m.DateTimeField(null=True)
    transmission = m.CharField(max_length=160, blank=True)
    acknowledged = m.DateTimeField(null=True)
    log = m.JSONField(default=list)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "house", "identity"],
                condition=m.Q(active=True),
                name="one_active_air_disclosure",
            ),
            m.UniqueConstraint(
                fields=["workspace", "house", "identity", "edition"],
                name="one_air_recipient_edition",
            ),
            m.UniqueConstraint(
                fields=["workspace", "identity", "transmission"],
                condition=~m.Q(transmission=""),
                name="air_disclosure_receipt",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "deadline"])]

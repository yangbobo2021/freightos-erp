# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..controls.models import Reviewed
from ..models import (
    CargoLine,
    Container,
    Customer,
    Document,
    Leg,
    Membership,
    Numbered,
    Record,
    Shipment,
)
from ..supply.models import units

P = m.PROTECT


class RailStation(Reviewed):
    network = m.CharField(max_length=40)
    code = m.CharField(max_length=50)
    name = m.CharField(max_length=140)
    operator = m.ForeignKey(Customer, on_delete=P, related_name="rail_stations")
    place = m.CharField(max_length=5)
    zone = m.CharField(max_length=64)
    address = m.CharField(max_length=250)
    yard = m.CharField(max_length=120, blank=True)
    transfer = m.PositiveIntegerField()
    gauges = m.JSONField()
    services = m.JSONField()
    categories = m.JSONField()

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "network", "code"],
                condition=~m.Q(state__in=["rejected", "withdrawn"]),
                name="unique_station_by_network",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "place"])]


class RailWagon(Reviewed):
    scheme = m.CharField(max_length=12)
    authority = m.CharField(max_length=48)
    serial = m.CharField(max_length=60)
    identity = m.CharField(max_length=120)
    owner = m.ForeignKey(Customer, on_delete=P, related_name="rail_wagons")
    tenure = m.CharField(max_length=12)
    kind = m.CharField(max_length=16)
    model = m.CharField(max_length=60)
    gauge = m.PositiveIntegerField()
    tare = units()
    payload = units()
    volume = units()
    length = units()
    categories = m.JSONField()
    patterns = m.JSONField()
    shared = m.BooleanField(default=False)
    reference = m.CharField(max_length=100)
    start = m.DateField()
    end = m.DateField()
    inspection = m.DateField()
    station = m.ForeignKey(RailStation, on_delete=P, related_name="wagons", null=True)
    last_at = m.DateTimeField(null=True)
    holder = m.CharField(max_length=140, blank=True)
    held = m.BooleanField(default=False)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "identity"],
                condition=~m.Q(state__in=["rejected", "withdrawn"]),
                name="unique_wagon_identity",
            ),
            m.CheckConstraint(condition=m.Q(end__gte=m.F("start")), name="wagon_term_order"),
        ]
        indexes = [m.Index(fields=["workspace", "state", "station"])]


class WagonRenewal(Reviewed):
    wagon = m.ForeignKey(RailWagon, on_delete=P, related_name="renewals")
    reference = m.CharField(max_length=100)
    end = m.DateField()
    inspection = m.DateField()
    original = m.JSONField()

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["wagon"], condition=m.Q(state="draft"), name="one_pending_wagon_renewal"
            ),
        ]


class WagonEvent(Numbered):
    wagon = m.ForeignKey(RailWagon, on_delete=P, related_name="events")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    kind = m.CharField(max_length=16)
    at = m.DateTimeField()
    origin = m.ForeignKey(RailStation, on_delete=P, null=True, related_name="+")
    station = m.ForeignKey(RailStation, on_delete=P, null=True, related_name="wagon_events")
    reference = m.CharField(max_length=100)
    counterparty = m.CharField(max_length=140)
    evidence = m.CharField(max_length=300)
    details = m.JSONField(default=dict)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["wagon", "kind", "reference"], name="rail_wagon_event_once"),
        ]


class RailTrain(Reviewed):
    carrier = m.ForeignKey(Customer, on_delete=P, related_name="trains")
    service = m.CharField(max_length=80)
    reference = m.CharField(max_length=100)
    gauge = m.PositiveIntegerField()
    categories = m.JSONField()
    origin = m.ForeignKey(RailStation, on_delete=P, related_name="+")
    destination = m.ForeignKey(RailStation, on_delete=P, related_name="+")
    departs = m.DateTimeField()
    arrives = m.DateTimeField()
    last_at = m.DateTimeField(null=True)
    current = m.PositiveIntegerField(default=0)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "carrier", "reference"],
                condition=~m.Q(state__in=["rejected", "void"]),
                name="distinct_carrier_train",
            ),
            m.CheckConstraint(
                condition=m.Q(departs__lt=m.F("arrives")), name="train_direction_time"
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "departs"])]


class RailCall(Record):
    train = m.ForeignKey(RailTrain, on_delete=P, related_name="calls")
    seq = m.PositiveIntegerField()
    station = m.ForeignKey(RailStation, on_delete=P, related_name="calls")
    start = m.DateTimeField()
    end = m.DateTimeField()
    cutoff = m.DateTimeField(null=True)
    drop = m.BooleanField(default=False)
    km = units(null=True)
    gross = units(null=True)
    length = units(null=True)
    positions = m.PositiveIntegerField(null=True)
    inbound = m.DateTimeField(null=True)
    outbound = m.DateTimeField(null=True)

    class Meta:
        ordering = ("seq",)
        constraints = [
            m.UniqueConstraint(fields=["train", "seq"], name="train_call_once"),
            m.CheckConstraint(condition=m.Q(start__lte=m.F("end")), name="station_call_time"),
        ]
        indexes = [m.Index(fields=["workspace", "station", "end"])]


class TrainWagon(Record):
    train = m.ForeignKey(RailTrain, on_delete=P, related_name="slots")
    wagon = m.ForeignKey(RailWagon, on_delete=P, related_name="slots")
    position = m.PositiveIntegerField()
    first = m.ForeignKey(RailCall, on_delete=P, related_name="origins")
    last = m.ForeignKey(RailCall, on_delete=P, related_name="destinations")
    reserve = units()
    state = m.CharField(max_length=16, default="planned")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    method = m.CharField(max_length=24)
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)
    criteria = m.JSONField(default=dict)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["train", "wagon"],
                condition=~m.Q(state="void"),
                name="single_wagon_per_train",
            )
        ]
        indexes = [m.Index(fields=["workspace", "wagon", "state"])]


class TrainChange(Record):
    train = m.ForeignKey(RailTrain, on_delete=P, related_name="changes")
    reference = m.CharField(max_length=100)
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    kind = m.CharField(max_length=16)
    minutes = m.IntegerField()
    first = m.PositiveIntegerField()
    original = m.JSONField()
    wagons = m.JSONField()
    evidence = m.CharField(max_length=300)

    class Meta:
        constraints = [m.UniqueConstraint(fields=["train", "reference"], name="train_notice_once")]


class RailOrder(Numbered):
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="rail_orders")
    leg = m.ForeignKey(Leg, on_delete=P, related_name="rail_orders", null=True)
    operator = m.ForeignKey(Customer, on_delete=P, related_name="rail_orders")
    origin = m.ForeignKey(RailStation, on_delete=P, related_name="departing_orders")
    destination = m.ForeignKey(RailStation, on_delete=P, related_name="arriving_orders")
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    reference = m.CharField(max_length=100)
    service = m.CharField(max_length=12)
    ready = m.DateTimeField()
    deadline = m.DateTimeField()
    transfers = m.PositiveSmallIntegerField(default=0)
    corridor = m.JSONField(default=list)
    restricted = m.BooleanField(default=False)
    excluded = m.JSONField(default=list)
    reload = m.BooleanField(default=False)
    pool = m.CharField(max_length=60, blank=True)
    instructions = m.CharField(max_length=500, blank=True)
    evidence = m.CharField(max_length=300)
    state = m.CharField(max_length=16, default="draft")
    booking = m.CharField(max_length=100, blank=True)
    revision = m.PositiveIntegerField(default=0)
    last_at = m.DateTimeField(null=True)
    confirmed_at = m.DateTimeField(null=True)
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "operator", "reference"],
                condition=~m.Q(state="void"),
                name="unique_rail_booking_request",
            ),
            m.UniqueConstraint(
                fields=["workspace", "operator", "booking"],
                condition=~m.Q(state="void") & ~m.Q(booking=""),
                name="unique_rail_confirmation",
            ),
            m.CheckConstraint(condition=m.Q(deadline__gt=m.F("ready")), name="rail_order_timing"),
        ]
        indexes = [m.Index(fields=["workspace", "state", "deadline"])]


class RailLot(Record):
    order = m.ForeignKey(RailOrder, on_delete=P, related_name="lots")
    mark = m.CharField(max_length=70)
    kind = m.CharField(max_length=16)
    box = m.ForeignKey(Container, on_delete=P, related_name="rail_lots", null=True)
    seal = m.CharField(max_length=40, blank=True)
    tare = units()
    packages = m.PositiveIntegerField()
    weight = units()
    volume = units()
    categories = m.JSONField()
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["order", "mark"], condition=m.Q(reason=""), name="live_rail_lot"
            ),
            m.UniqueConstraint(
                fields=["order", "box"], condition=m.Q(reason=""), name="one_box_per_order_lot"
            ),
            m.CheckConstraint(
                condition=m.Q(weight__gt=0, packages__gt=0), name="rail_lot_nonempty"
            ),
        ]

    @property
    def gross(self):
        return self.weight + self.tare


class RailPart(Record):
    lot = m.ForeignKey(RailLot, on_delete=P, related_name="parts")
    cargo = m.ForeignKey(CargoLine, on_delete=P, null=True, related_name="rail_parts")
    packages = m.PositiveIntegerField()
    weight = units()
    volume = units()
    goods = m.CharField(max_length=200)
    packing = m.CharField(max_length=80)
    category = m.CharField(max_length=16)

    class Meta:
        constraints = [
            m.CheckConstraint(
                condition=m.Q(weight__gt=0, packages__gt=0), name="rail_part_nonempty"
            )
        ]


class RailMessage(Record):
    order = m.ForeignKey(RailOrder, on_delete=P, related_name="messages")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    revision = m.PositiveIntegerField()
    at = m.DateTimeField()
    action = m.CharField(max_length=20)
    reference = m.CharField(max_length=100)
    counterparty = m.CharField(max_length=140)
    evidence = m.CharField(max_length=300)
    content = m.JSONField(default=dict)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["order", "action", "reference"], name="rail_booking_reply_unique"
            )
        ]


class RailPlan(Numbered):
    order = m.ForeignKey(RailOrder, on_delete=P, related_name="plans")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    policy = m.CharField(max_length=16)
    state = m.CharField(max_length=16, default="active")
    analysis = m.JSONField()
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["order"],
                condition=m.Q(state__in=["active", "moving"]),
                name="one_active_rail_plan",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state"])]


class RailHop(Record):
    plan = m.ForeignKey(RailPlan, on_delete=P, related_name="hops")
    train = m.ForeignKey(RailTrain, on_delete=P, related_name="hops")
    seq = m.PositiveIntegerField()
    first = m.ForeignKey(RailCall, on_delete=P, related_name="boardings")
    last = m.ForeignKey(RailCall, on_delete=P, related_name="alightings")
    state = m.CharField(max_length=16, default="planned")
    loaded_at = m.DateTimeField(null=True)
    departed_at = m.DateTimeField(null=True)
    arrived_at = m.DateTimeField(null=True)
    unloaded_at = m.DateTimeField(null=True)

    class Meta:
        ordering = ("seq",)
        constraints = [
            m.UniqueConstraint(fields=["plan", "seq"], name="rail_hop_once"),
            m.UniqueConstraint(fields=["plan", "train"], name="distinct_plan_train"),
        ]


class RailLoad(Record):
    hop = m.ForeignKey(RailHop, on_delete=P, related_name="loads")
    lot = m.ForeignKey(RailLot, on_delete=P, related_name="loads")
    slot = m.ForeignKey(TrainWagon, on_delete=P, related_name="loads")
    transfer = m.CharField(max_length=16)
    state = m.CharField(max_length=16, default="planned")

    class Meta:
        constraints = [m.UniqueConstraint(fields=["hop", "lot"], name="rail_lot_per_hop")]
        indexes = [m.Index(fields=["workspace", "state", "slot"])]


class RailNote(Reviewed):
    plan = m.ForeignKey(RailPlan, on_delete=P, related_name="notes")
    issuer = m.ForeignKey(Customer, on_delete=P, related_name="rail_notes")
    predecessor = m.ForeignKey("self", on_delete=P, null=True, related_name="reconsigned")
    replaces = m.OneToOneField("self", on_delete=P, null=True, related_name="replacement")
    edition = m.PositiveIntegerField()
    reference = m.CharField(max_length=100)
    profile = m.CharField(max_length=16)
    first = m.PositiveIntegerField()
    last = m.PositiveIntegerField()
    boundary = m.ForeignKey(RailStation, on_delete=P, null=True, related_name="boundaries")
    medium = m.CharField(max_length=20)
    issued = m.DateField()
    takeover = m.DateField()
    terms = m.JSONField()
    facts = m.JSONField()
    proposal = m.JSONField(default=dict)
    digest = m.CharField(max_length=64)
    actor = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    receipt = m.CharField(max_length=100, blank=True)
    counterparty = m.CharField(max_length=140, blank=True)
    accepted_at = m.DateTimeField(null=True)
    authority = m.CharField(max_length=300, blank=True)
    original = m.CharField(max_length=300, blank=True)
    signature = m.CharField(max_length=240, blank=True)
    withdrawal = m.JSONField(default=dict)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.CheckConstraint(condition=m.Q(first__lte=m.F("last")), name="rail_note_order"),
            m.UniqueConstraint(
                fields=["workspace", "issuer", "reference"],
                condition=~m.Q(state__in=["rejected", "void"]),
                name="issuer_note_once",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "profile", "state"])]


class RailCoverage(Record):
    note = m.ForeignKey(RailNote, on_delete=P, related_name="coverage")
    load = m.ForeignKey(RailLoad, on_delete=P, related_name="coverage")
    active = m.BooleanField(default=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["load"], condition=m.Q(active=True), name="rail_note_one_cover"
            )
        ]


class RailAttachment(Record):
    note = m.ForeignKey(RailNote, on_delete=P, related_name="attachments")
    document = m.ForeignKey(Document, on_delete=P, null=True, related_name="rail_attachments")
    label = m.CharField(max_length=140)
    reference = m.CharField(max_length=120)
    held_by = m.CharField(max_length=200)
    checksum = m.CharField(max_length=64, blank=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["note", "reference", "label"], name="rail_note_attachment_once"
            )
        ]


class RailEvent(Numbered):
    train = m.ForeignKey(RailTrain, on_delete=P, related_name="events")
    call = m.ForeignKey(RailCall, on_delete=P, related_name="events")
    hop = m.ForeignKey(RailHop, on_delete=P, null=True, related_name="events")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    kind = m.CharField(max_length=20)
    at = m.DateTimeField()
    reference = m.CharField(max_length=100)
    counterparty = m.CharField(max_length=140)
    evidence = m.CharField(max_length=300)
    details = m.JSONField(default=dict)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["call", "hop", "kind", "reference"], name="hop_event_reference"
            ),
            m.UniqueConstraint(
                fields=["call", "kind", "reference"],
                condition=m.Q(hop__isnull=True),
                name="train_event_reference",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "train", "at"])]


class RailAuthority(Record):
    hop = m.ForeignKey(RailHop, on_delete=P, related_name="authorities")
    call = m.ForeignKey(RailCall, on_delete=P, related_name="authorities")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    kind = m.CharField(max_length=20)
    at = m.DateTimeField()
    reference = m.CharField(max_length=100)
    counterparty = m.CharField(max_length=140)
    evidence = m.CharField(max_length=300)
    point = m.CharField(max_length=160)
    effect = m.CharField(max_length=12)
    withdrawal = m.JSONField(default=dict)
    active = m.BooleanField(default=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["hop", "call", "kind"],
                condition=m.Q(active=True),
                name="rail_authority_once",
            )
        ]


class RailVariance(Reviewed):
    hop = m.ForeignKey(RailHop, on_delete=P, related_name="variances")
    at = m.DateTimeField()
    reference = m.CharField(max_length=100)
    counterparty = m.CharField(max_length=140)
    place = m.CharField(max_length=180)
    report = m.CharField(max_length=300, blank=True)
    outcome = m.CharField(max_length=16, blank=True)
    settled_at = m.DateTimeField(null=True)
    event = m.OneToOneField(RailEvent, on_delete=P, related_name="variance", null=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["hop"],
                condition=m.Q(state__in=("draft", "approved", "applied")),
                name="one_rail_variance",
            ),
            m.UniqueConstraint(fields=["hop", "reference"], name="rail_variance_receipt"),
        ]


class RailObservation(Record):
    variance = m.ForeignKey(RailVariance, on_delete=P, related_name="observations")
    lot = m.ForeignKey(RailLot, on_delete=P, related_name="observations")
    packages = m.PositiveIntegerField()
    damaged = m.PositiveIntegerField()
    weight = units()
    seal = m.CharField(max_length=40, blank=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["variance", "lot"], name="rail_observe_one_lot"),
            m.CheckConstraint(
                condition=m.Q(damaged__lte=m.F("packages")), name="rail_observed_damaged"
            ),
        ]


class RailDelivery(Numbered):
    order = m.ForeignKey(RailOrder, on_delete=P, related_name="receipts")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    at = m.DateTimeField()
    kind = m.CharField(max_length=16)
    reference = m.CharField(max_length=100)
    counterparty = m.CharField(max_length=140)
    evidence = m.CharField(max_length=300)
    authority = m.CharField(max_length=200)
    place = m.CharField(max_length=180)
    channel = m.CharField(max_length=20, blank=True)
    signature = m.BinaryField(null=True)
    signed_hash = m.CharField(max_length=64, blank=True)
    photo = m.BinaryField(null=True)
    photo_hash = m.CharField(max_length=64, blank=True)
    mime = m.CharField(max_length=24, blank=True)
    authorised = m.BooleanField(default=False)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["order", "reference"], name="rail_receipt_reference"),
            m.UniqueConstraint(
                fields=["order"], condition=m.Q(kind="settle"), name="rail_close_delivery"
            ),
        ]


class RailReceiptLine(Record):
    receipt = m.ForeignKey(RailDelivery, on_delete=P, related_name="lines")
    lot = m.ForeignKey(RailLot, on_delete=P, related_name="distributions")
    packages = m.PositiveIntegerField()
    damaged = m.PositiveIntegerField()

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["receipt", "lot"], name="one_lot_per_receipt"),
            m.CheckConstraint(
                condition=m.Q(damaged__lte=m.F("packages"), packages__gt=0),
                name="rail_deliver_damaged",
            ),
        ]


class RailIssue(Reviewed):
    train = m.ForeignKey(RailTrain, on_delete=P, related_name="incidents")
    call = m.ForeignKey(RailCall, on_delete=P, related_name="incidents")
    alternative = m.ForeignKey(RailTrain, on_delete=P, null=True, related_name="reliefs")
    kind = m.CharField(max_length=12)
    at = m.DateTimeField()
    expected = m.DateTimeField()
    reference = m.CharField(max_length=100)
    counterparty = m.CharField(max_length=140)
    place = m.CharField(max_length=180)
    circumstances = m.CharField(max_length=500)
    analysis = m.JSONField(default=dict)
    resolved_at = m.DateTimeField(null=True)
    resolution = m.JSONField(default=dict)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(fields=["train", "reference"], name="rail_interruption_once"),
            m.UniqueConstraint(
                fields=["train"], condition=m.Q(kind="hold", state="open"), name="rail_service_hold"
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "at"])]


class RailNotice(Record):
    issue = m.ForeignKey(RailIssue, on_delete=P, related_name="updates")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    at = m.DateTimeField()
    reference = m.CharField(max_length=100)
    counterparty = m.CharField(max_length=140)
    evidence = m.CharField(max_length=300)
    expected = m.DateTimeField()
    analysis = m.JSONField()

    class Meta:
        constraints = [m.UniqueConstraint(fields=["issue", "reference"], name="rail_delay_unique")]


class RailSetAside(Record):
    issue = m.ForeignKey(RailIssue, on_delete=P, related_name="affected_slots")
    slot = m.OneToOneField(TrainWagon, on_delete=P, related_name="separation")
    last = m.ForeignKey(RailCall, on_delete=P, related_name="+")
    replacement = m.OneToOneField(TrainWagon, on_delete=P, null=True, related_name="relief")
    weights = m.JSONField(default=dict)


class RailIncidentHop(Record):
    issue = m.ForeignKey(RailIssue, on_delete=P, related_name="affected_hops")
    hop = m.ForeignKey(RailHop, on_delete=P, related_name="incidents")
    first = m.ForeignKey(RailCall, on_delete=P, related_name="+")
    last = m.ForeignKey(RailCall, on_delete=P, related_name="+")
    allocations = m.JSONField(default=list)

    class Meta:
        constraints = [m.UniqueConstraint(fields=["issue", "hop"], name="rail_affected_once")]


class RailStay(Numbered):
    event = m.ForeignKey(WagonEvent, on_delete=P, related_name="stays")
    wagon = m.ForeignKey(RailWagon, on_delete=P, related_name="stays")
    station = m.ForeignKey(RailStation, on_delete=P, related_name="stays")
    call = m.ForeignKey(RailCall, on_delete=P, related_name="stays", null=True)
    box = m.ForeignKey(Container, on_delete=P, related_name="rail_stays", null=True)
    operator = m.ForeignKey(Customer, on_delete=P, related_name="rail_stays")
    identity = m.CharField(max_length=160)
    purpose = m.CharField(max_length=12)
    state = m.CharField(max_length=12, default="open")
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    reference = m.CharField(max_length=100)
    care = m.CharField(max_length=160, blank=True)
    location = m.CharField(max_length=160)
    region = m.CharField(max_length=100, blank=True)
    eta = m.DateTimeField(null=True)
    interchange = m.DateTimeField(null=True)
    constructive = m.DateTimeField(null=True)
    notified = m.DateTimeField(null=True)
    notification = m.CharField(max_length=180, blank=True)
    ordered = m.DateTimeField(null=True)
    entered = m.DateTimeField()
    placed = m.DateTimeField()
    ended = m.DateTimeField(null=True)
    evidence = m.CharField(max_length=300)
    basis = m.CharField(max_length=64)
    facts = m.JSONField()
    forecast = m.JSONField(default=dict)
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["station", "reference"],
                condition=~m.Q(state="void"),
                name="rail_placement_voucher",
            ),
            m.UniqueConstraint(
                fields=["event", "identity"],
                condition=~m.Q(state="void"),
                name="rail_placement_event",
            ),
            m.UniqueConstraint(
                fields=["workspace", "identity"],
                condition=m.Q(state__in=["review", "open"]),
                name="rail_placement_pending",
            ),
            m.CheckConstraint(
                condition=m.Q(placed__gte=m.F("entered"))
                & (m.Q(ended__isnull=True) | m.Q(ended__gte=m.F("placed"))),
                name="rail_placement_order",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "station", "purpose", "state", "ended"])]


class RailStayShare(Record):
    stay = m.ForeignKey(RailStay, on_delete=P, related_name="shares")
    order = m.ForeignKey(RailOrder, on_delete=P, related_name="stays")
    weight = units()
    packages = m.PositiveIntegerField()

    class Meta:
        constraints = [m.UniqueConstraint(fields=["stay", "order"], name="rail_stay_share_once")]


class RailStayRelease(Reviewed):
    stay = m.ForeignKey(RailStay, on_delete=P, related_name="releases")
    at = m.DateTimeField()
    reference = m.CharField(max_length=100)
    counterparty = m.CharField(max_length=140)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["stay"],
                condition=m.Q(state__in=("draft", "active")),
                name="rail_one_stay_release",
            ),
        ]


class RailTariff(Reviewed):
    station = m.ForeignKey(RailStation, on_delete=P, related_name="tariffs")
    operator = m.ForeignKey(Customer, on_delete=P, related_name="rail_rates")
    party = m.ForeignKey(Customer, on_delete=P, related_name="rail_contracts")
    agreement = m.CharField(max_length=160)
    direction = m.CharField(max_length=2)
    service = m.CharField(max_length=20)
    equipment = m.CharField(max_length=8)
    purpose = m.CharField(max_length=12)
    start = m.DateField()
    end = m.DateField()
    calendar = m.ForeignKey("ops.WorkCalendar", on_delete=P, related_name="rail_rates", null=True)
    currency = m.CharField(max_length=3)
    method = m.CharField(max_length=12)
    trigger = m.CharField(max_length=15)
    free = m.PositiveIntegerField()
    terms = m.JSONField()
    tiers = m.JSONField()
    allocation = m.CharField(max_length=12)
    charges = m.JSONField(default=list)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.CheckConstraint(condition=m.Q(start__lte=m.F("end")), name="rail_price_date_order"),
        ]
        indexes = [m.Index(fields=["workspace", "state", "station", "direction", "party"])]


class RailWaiver(Reviewed):
    stay = m.ForeignKey(RailStay, on_delete=P, related_name="waivers")
    tariff = m.ForeignKey(RailTariff, on_delete=P, related_name="waivers")
    reference = m.CharField(max_length=100)
    start = m.DateTimeField()
    end = m.DateTimeField()
    cause = m.CharField(max_length=15)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.CheckConstraint(condition=m.Q(start__lt=m.F("end")), name="rail_pause_order"),
            m.UniqueConstraint(
                fields=["stay", "tariff", "reference"],
                condition=m.Q(state__in=["draft", "active"]),
                name="rail_waiver_once",
            ),
        ]


class RailBill(Reviewed):
    tariff = m.ForeignKey(RailTariff, on_delete=P, related_name="bills")
    party = m.ForeignKey(Customer, on_delete=P, related_name="rail_statements")
    direction = m.CharField(max_length=2)
    start = m.DateField()
    end = m.DateField()
    profile = m.CharField(max_length=20)
    currency = m.CharField(max_length=3)
    amount = m.DecimalField(max_digits=17, decimal_places=3)
    stated = m.DecimalField(max_digits=17, decimal_places=3, null=True)
    authority = m.CharField(max_length=200)
    explanation = m.CharField(max_length=300, blank=True)
    snapshot = m.CharField(max_length=64)
    facts = m.JSONField()
    invoice = m.CharField(max_length=100, blank=True)
    issued = m.DateTimeField(null=True)
    issued_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    posting = m.CharField(max_length=300, blank=True)
    due = m.DateField(null=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.CheckConstraint(condition=m.Q(start__lte=m.F("end")), name="rail_period_order"),
            m.CheckConstraint(condition=m.Q(amount__gte=0), name="rail_valid_total"),
            m.UniqueConstraint(
                fields=["party", "direction", "invoice"],
                condition=m.Q(state__in=["issued", "disputed"]),
                name="rail_invoice_once",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "party", "direction"])]


class RailDebit(Record):
    bill = m.ForeignKey(RailBill, on_delete=P, related_name="items")
    stay = m.ForeignKey(RailStay, on_delete=P, related_name="debits")
    direction = m.CharField(max_length=2)
    service = m.CharField(max_length=20)
    amount = m.DecimalField(max_digits=17, decimal_places=3)
    active = m.BooleanField(default=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["stay", "direction", "service"],
                condition=m.Q(active=True),
                name="rail_dwell_billed_once",
            )
        ]


class RailVoucher(Record):
    bill = m.ForeignKey(RailBill, on_delete=P, related_name="vouchers")
    direction = m.CharField(max_length=2)
    issuer = m.CharField(max_length=100)
    reference = m.CharField(max_length=100)
    line = m.CharField(max_length=24)
    active = m.BooleanField(default=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["workspace", "direction", "issuer", "reference", "line"],
                condition=m.Q(active=True),
                name="rail_voucher_line_once",
            )
        ]


class RailPosting(Record):
    bill = m.ForeignKey(RailBill, on_delete=P, related_name="postings")
    order = m.ForeignKey(RailOrder, on_delete=P, related_name="postings", null=True)
    charge = m.OneToOneField("ops.Charge", on_delete=P, related_name="rail_posting")

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["bill", "order"], name="rail_order_posting_once"),
            m.UniqueConstraint(
                fields=["bill"], condition=m.Q(order__isnull=True), name="rail_posting_empty_once"
            ),
        ]


class RailDispute(Reviewed):
    bill = m.ForeignKey(RailBill, on_delete=P, related_name="disputes")
    reference = m.CharField(max_length=100)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(fields=["bill", "reference"], name="rail_dispute_once"),
            m.UniqueConstraint(
                fields=["bill"], condition=m.Q(state="open"), name="rail_one_open_dispute"
            ),
        ]

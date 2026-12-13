# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..controls.models import Reviewed
from ..models import CargoLine, Container, Customer, Leg, Membership, Numbered, Record, Shipment
from ..supply.models import units

P = m.PROTECT
CURRENT = ~m.Q(state__in=["rejected", "withdrawn"])


class RiverTerminal(Reviewed):
    network = m.CharField(max_length=40)
    code = m.CharField(max_length=50)
    name = m.CharField(max_length=140)
    operator = m.ForeignKey(Customer, on_delete=P, related_name="river_terminals")
    place = m.CharField(max_length=5)
    zone = m.CharField(max_length=64)
    address = m.CharField(max_length=250)
    ris = m.CharField(max_length=40, blank=True)
    services = m.JSONField()
    categories = m.JSONField()
    transfer = m.PositiveIntegerField()
    refresh = m.PositiveIntegerField()

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "network", "code"],
                condition=CURRENT,
                name="river_terminal_identity",
            ),
            m.UniqueConstraint(
                fields=["workspace", "ris"],
                condition=CURRENT & ~m.Q(ris=""),
                name="river_terminal_ris",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "place", "state"])]


class Capacity(Reviewed):
    payload = units()
    volume = units()
    teu = units()
    plugs = m.PositiveIntegerField()
    start = m.DateField()
    end = m.DateField()
    reference = m.CharField(max_length=100)

    class Meta(Reviewed.Meta):
        abstract = True


class RiverCraft(Capacity):
    scheme = m.CharField(max_length=12)
    authority = m.CharField(max_length=80)
    serial = m.CharField(max_length=50)
    identity = m.CharField(max_length=150)
    name = m.CharField(max_length=140)
    flag = m.CharField(max_length=2)
    owner = m.ForeignKey(Customer, on_delete=P, related_name="river_fleet")
    tenure = m.CharField(max_length=16)
    kind = m.CharField(max_length=16)
    categories = m.JSONField(default=list)
    services = m.JSONField(default=list)
    inspection = m.DateField()
    held = m.BooleanField(default=False)

    class Meta(Capacity.Meta):
        constraints = [
            *Capacity.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "identity"], condition=CURRENT, name="river_craft_identity"
            ),
            m.CheckConstraint(
                condition=m.Q(end__gte=m.F("start"), inspection__gte=m.F("start")),
                name="river_craft_term",
            ),
        ]


class RiverSet(Capacity):
    operator = m.ForeignKey(Customer, on_delete=P, related_name="river_sets")
    name = m.CharField(max_length=140)
    lead = m.ForeignKey(RiverCraft, on_delete=P, related_name="leads")

    class Meta(Capacity.Meta):
        constraints = [
            *Capacity.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "operator", "reference"],
                condition=CURRENT,
                name="river_contract_identity",
            ),
            m.CheckConstraint(condition=m.Q(end__gte=m.F("start")), name="river_set_term"),
        ]


class RiverMember(Record):
    formation = m.ForeignKey(RiverSet, on_delete=P, related_name="members")
    vessel = m.ForeignKey(RiverCraft, on_delete=P, related_name="memberships")
    position = m.PositiveIntegerField()

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["formation", "position"], name="river_member_order"),
            m.UniqueConstraint(fields=["formation", "vessel"], name="river_member_one"),
        ]


class RiverWindow(Reviewed):
    terminal = m.ForeignKey(RiverTerminal, on_delete=P, related_name="windows")
    berth = m.CharField(max_length=70)
    start = m.DateTimeField()
    end = m.DateTimeField()
    setup = m.PositiveIntegerField()
    moves_hour = m.PositiveIntegerField()
    kg_hour = m.PositiveIntegerField()
    held = m.BooleanField(default=False)
    reference = m.CharField(max_length=100)

    class Meta(Reviewed.Meta):
        indexes = [m.Index(fields=["terminal", "berth", "start", "end"])]
        constraints = [
            *Reviewed.Meta.constraints,
            m.CheckConstraint(condition=m.Q(end__gt=m.F("start")), name="river_window_order"),
        ]


class RiverVoyage(Numbered):
    formation = m.ForeignKey(RiverSet, on_delete=P, related_name="voyages")
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    voyage = m.CharField(max_length=70)
    revision = m.PositiveIntegerField(default=1)
    state = m.CharField(max_length=16, default="planned")
    start = m.DateTimeField()
    end = m.DateTimeField()
    latest = m.DateTimeField()
    requested = m.DateTimeField(null=True)
    reference = m.CharField(max_length=100, blank=True)
    evidence = m.CharField(max_length=300)
    plan = m.JSONField()

    class Meta(Numbered.Meta):
        indexes = [m.Index(fields=["workspace", "start", "end"])]
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "formation", "voyage"],
                condition=~m.Q(state="void"),
                name="river_voyage_no",
            ),
            m.CheckConstraint(condition=m.Q(end__gt=m.F("start")), name="river_voyage_order"),
        ]


class RiverCall(Record):
    run = m.ForeignKey(RiverVoyage, on_delete=P, related_name="calls")
    revision = m.PositiveIntegerField()
    seq = m.PositiveIntegerField()
    window = m.ForeignKey(RiverWindow, on_delete=P, related_name="calls")
    terminal = m.ForeignKey(RiverTerminal, on_delete=P, related_name="calls")
    start = m.DateTimeField()
    end = m.DateTimeField()
    sail = m.PositiveIntegerField()
    idle = m.PositiveIntegerField()
    moves = m.PositiveIntegerField()
    loose = units()
    state = m.CharField(max_length=16, default="planned")
    held = m.BooleanField(default=True)
    visit = m.CharField(max_length=100, blank=True)
    arrived = m.DateTimeField(null=True)
    departed = m.DateTimeField(null=True)

    class Meta:
        indexes = [m.Index(fields=["window", "held", "start", "end"])]
        constraints = [
            m.UniqueConstraint(fields=["run", "revision", "seq"], name="river_visit_ordinal"),
            m.UniqueConstraint(
                fields=["terminal", "visit"],
                condition=~m.Q(visit="") & m.Q(held=True),
                name="river_visit_id",
            ),
            m.CheckConstraint(condition=m.Q(end__gt=m.F("start")), name="river_call_order"),
        ]


class RiverRotationLog(Record):
    run = m.ForeignKey(RiverVoyage, on_delete=P, related_name="logs")
    revision = m.PositiveIntegerField()
    call = m.ForeignKey(RiverCall, on_delete=P, null=True, related_name="logs")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    kind = m.CharField(max_length=20)
    at = m.DateTimeField()
    reference = m.CharField(max_length=100, blank=True)
    evidence = m.CharField(max_length=300)
    details = m.JSONField(default=dict)


class RiverOrder(Numbered):
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    shipment = m.ForeignKey(Shipment, on_delete=P, null=True, related_name="river_orders")
    leg = m.ForeignKey(Leg, on_delete=P, null=True, related_name="river_orders")
    customer = m.ForeignKey(Customer, on_delete=P, related_name="river_orders")
    operator = m.ForeignKey(Customer, on_delete=P, related_name="river_contracts")
    reference = m.CharField(max_length=100)
    origin = m.ForeignKey(RiverTerminal, on_delete=P, related_name="departures")
    destination = m.ForeignKey(RiverTerminal, on_delete=P, related_name="arrivals")
    ready = m.DateTimeField()
    deadline = m.DateTimeField()
    transfers = m.PositiveIntegerField()
    service = m.CharField(max_length=16)
    instructions = m.CharField(max_length=500, blank=True)
    evidence = m.CharField(max_length=300)
    state = m.CharField(max_length=16, default="draft")
    booking = m.CharField(max_length=100, blank=True)
    confirmed = m.DateTimeField(null=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "customer", "reference"],
                condition=~m.Q(state="void"),
                name="river_order_ref",
            ),
            m.UniqueConstraint(
                fields=["workspace", "operator", "booking"],
                condition=~m.Q(state="void") & ~m.Q(booking=""),
                name="river_order_booking",
            ),
            m.CheckConstraint(condition=m.Q(deadline__gt=m.F("ready")), name="river_order_times"),
        ]
        indexes = [m.Index(fields=["workspace", "state", "ready"])]


class RiverLot(Record):
    order = m.ForeignKey(RiverOrder, on_delete=P, related_name="lots")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    mark = m.CharField(max_length=70)
    box = m.ForeignKey(Container, on_delete=P, related_name="river_lots", null=True)
    code = m.CharField(max_length=11, blank=True)
    owner = m.ForeignKey(Customer, on_delete=P, related_name="river_boxes", null=True)
    equipment = m.CharField(max_length=12, blank=True)
    seal = m.CharField(max_length=40, blank=True)
    tare = units(default=0)
    extras = units(default=0)
    gross_limit = units(default=0)
    teu = units(default=0)
    powered = m.BooleanField(default=False)
    packages = m.PositiveIntegerField(default=0)
    weight = units(default=0)
    volume = units(default=0)
    categories = m.JSONField(default=list)
    reason = m.CharField(max_length=300, blank=True)
    evidence = m.CharField(max_length=300)

    @property
    def gross(self):
        return self.weight + self.tare + self.extras

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["order", "mark"], condition=m.Q(reason=""), name="river_lot_mark"
            ),
            m.UniqueConstraint(
                fields=["order", "code"],
                condition=m.Q(reason="") & ~m.Q(code=""),
                name="river_lot_code",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "code"])]


class RiverPart(Record):
    lot = m.ForeignKey(RiverLot, on_delete=P, related_name="parts")
    cargo = m.ForeignKey(CargoLine, on_delete=P, related_name="river_parts", null=True)
    goods = m.CharField(max_length=200)
    category = m.CharField(max_length=16)
    packages = m.PositiveIntegerField()
    weight = units()
    volume = units()


class RiverOrderLog(Record):
    order = m.ForeignKey(RiverOrder, on_delete=P, related_name="logs")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    kind = m.CharField(max_length=20)
    at = m.DateTimeField()
    reference = m.CharField(max_length=100)
    evidence = m.CharField(max_length=300)
    details = m.JSONField(default=dict)


class RiverAllocation(Numbered):
    order = m.ForeignKey(RiverOrder, on_delete=P, related_name="plans")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    policy = m.CharField(max_length=16)
    fingerprint = m.CharField(max_length=64)
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)
    state = m.CharField(max_length=16, default="active")
    start = m.DateTimeField()
    end = m.DateTimeField()
    expected = m.DateTimeField()

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["order"], condition=m.Q(state="active"), name="river_active_allocation"
            ),
        ]


class RiverHop(Record):
    plan = m.ForeignKey(RiverAllocation, on_delete=P, related_name="hops")
    seq = m.PositiveIntegerField()
    run = m.ForeignKey(RiverVoyage, on_delete=P, related_name="hops")
    first = m.ForeignKey(RiverCall, on_delete=P, related_name="loads_out")
    last = m.ForeignKey(RiverCall, on_delete=P, related_name="loads_in")
    delay = m.PositiveIntegerField()
    samples = m.PositiveIntegerField()

    class Meta:
        constraints = [m.UniqueConstraint(fields=["plan", "seq"], name="river_plan_step")]


class RiverLoad(Record):
    hop = m.ForeignKey(RiverHop, on_delete=P, related_name="loads")
    lot = m.ForeignKey(RiverLot, on_delete=P, related_name="allocations")
    vessel = m.ForeignKey(RiverCraft, on_delete=P, related_name="loads")
    active = m.BooleanField(default=True)
    state = m.CharField(max_length=16, default="reserved")
    loaded = m.DateTimeField(null=True)
    unloaded = m.DateTimeField(null=True)

    class Meta:
        constraints = [m.UniqueConstraint(fields=["hop", "lot"], name="river_load_lot")]
        indexes = [m.Index(fields=["vessel", "active"])]


class RiverNotice(Numbered):
    load = m.ForeignKey(RiverLoad, on_delete=P, related_name="notices")
    call = m.ForeignKey(RiverCall, on_delete=P, related_name="notices")
    side = m.CharField(max_length=8)
    state = m.CharField(max_length=16, default="open")
    issuer = m.ForeignKey(Customer, on_delete=P, related_name="+", null=True)
    nominee = m.ForeignKey(Customer, on_delete=P, related_name="river_nominations", null=True)
    nomination = m.CharField(max_length=100, blank=True)
    authorised = m.DateTimeField(null=True)
    until = m.DateTimeField(null=True)
    query = m.CharField(max_length=100, blank=True)
    status = m.CharField(max_length=16, blank=True)
    snapshot = m.DateTimeField(null=True)
    fresh = m.DateTimeField(null=True)
    revision = m.PositiveIntegerField(default=0)
    request = m.CharField(max_length=100, blank=True)
    response = m.CharField(max_length=100, blank=True)
    cancellation = m.CharField(max_length=100, blank=True)
    valid_from = m.DateTimeField(null=True)
    valid_to = m.DateTimeField(null=True)
    last_at = m.DateTimeField(null=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["load", "side"], name="river_notice_by_side"),
        ]
        indexes = [m.Index(fields=["workspace", "state", "fresh"])]


class RiverNoticeEvent(Record):
    notice = m.ForeignKey(RiverNotice, on_delete=P, related_name="events")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    kind = m.CharField(max_length=16)
    revision = m.PositiveIntegerField()
    at = m.DateTimeField()
    reference = m.CharField(max_length=100)
    evidence = m.CharField(max_length=300)
    details = m.JSONField(default=dict)
    batch = m.CharField(max_length=64, blank=True)
    row = m.PositiveIntegerField(null=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["notice", "kind", "reference"], name="river_notice_event_unique"
            )
        ]


class RiverMovement(Numbered):
    run = m.ForeignKey(RiverVoyage, on_delete=P, related_name="movements")
    call = m.ForeignKey(RiverCall, on_delete=P, related_name="movements")
    load = m.ForeignKey(RiverLoad, on_delete=P, null=True, related_name="movements")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    kind = m.CharField(max_length=16)
    at = m.DateTimeField()
    reference = m.CharField(max_length=100)
    counterparty = m.CharField(max_length=140)
    evidence = m.CharField(max_length=300)
    facts = m.JSONField(default=dict)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["call", "kind"],
                condition=m.Q(load__isnull=True),
                name="river_once_movement",
            ),
            m.UniqueConstraint(
                fields=["load", "kind"], condition=m.Q(load__isnull=False), name="river_once_load"
            ),
        ]
        indexes = [m.Index(fields=["run", "at"])]


class RiverSignoff(Numbered):
    order = m.ForeignKey(RiverOrder, on_delete=P, related_name="receipts")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    at = m.DateTimeField()
    reference = m.CharField(max_length=100)
    counterparty = m.CharField(max_length=140)
    evidence = m.CharField(max_length=300)
    authority = m.CharField(max_length=200)
    place = m.CharField(max_length=180)
    signature = m.BinaryField(null=True)
    signed_hash = m.CharField(max_length=64, blank=True)
    photo = m.BinaryField(null=True)
    photo_hash = m.CharField(max_length=64, blank=True)
    mime = m.CharField(max_length=24, blank=True)
    authorised = m.BooleanField(default=False)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["order", "reference"], name="river_receipt_ref"),
        ]


class RiverReceiptLot(Record):
    receipt = m.ForeignKey(RiverSignoff, on_delete=P, related_name="lines")
    lot = m.OneToOneField(RiverLot, on_delete=P, related_name="receipt_line")
    packages = m.PositiveIntegerField()
    weight = units()
    seal = m.CharField(max_length=40, blank=True)


class RiverChange(Reviewed):
    run = m.ForeignKey(RiverVoyage, on_delete=P, related_name="changes")
    notified = m.DateTimeField()
    reference = m.CharField(max_length=100)
    earliest = m.DateTimeField()
    latest = m.DateTimeField()
    policy = m.CharField(max_length=16)
    before = m.JSONField()
    after = m.JSONField()
    risks = m.JSONField(default=list)
    snapshot = m.CharField(max_length=64)
    accepted = m.DateTimeField(null=True)
    confirmations = m.JSONField(default=list)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["run"], condition=m.Q(state="draft"), name="river_one_change"
            ),
            m.UniqueConstraint(fields=["run", "reference"], name="river_change_ref"),
        ]


class RiverRecovery(Reviewed):
    order = m.ForeignKey(RiverOrder, on_delete=P, related_name="recoveries")
    previous = m.ForeignKey(RiverAllocation, on_delete=P, related_name="interruptions")
    replacement = m.OneToOneField(RiverAllocation, on_delete=P, related_name="rescue", null=True)
    hop = m.ForeignKey(RiverHop, on_delete=P, related_name="interruptions")
    kind = m.CharField(max_length=16)
    reference = m.CharField(max_length=100)
    at = m.DateTimeField()
    custody = m.CharField(max_length=200)
    terminal = m.ForeignKey(RiverTerminal, on_delete=P, related_name="recoveries")
    ready = m.DateTimeField()
    deadline = m.DateTimeField()
    transfers = m.PositiveIntegerField()
    authority = m.CharField(max_length=200)
    released = m.DateTimeField(null=True)
    release_ref = m.CharField(max_length=100, blank=True)
    booked = m.DateTimeField(null=True)
    new_ref = m.CharField(max_length=100, blank=True)
    booking_evidence = m.CharField(max_length=300, blank=True)
    extensions = m.JSONField(default=list)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["order"],
                condition=m.Q(state__in=("draft", "active")),
                name="river_recovery_open",
            ),
            m.UniqueConstraint(fields=["order", "reference"], name="river_recovery_reference"),
        ]


class RiverVariance(Reviewed):
    load = m.ForeignKey(RiverLoad, on_delete=P, related_name="variances")
    at = m.DateTimeField()
    counterparty = m.CharField(max_length=140)
    reference = m.CharField(max_length=100)
    expected = m.JSONField()
    packages = m.PositiveIntegerField()
    weight = units()
    seal = m.CharField(max_length=40, blank=True)
    damage = m.CharField(max_length=300, blank=True)
    custody = m.CharField(max_length=200)
    claim = m.CharField(max_length=100, blank=True)
    agreed = m.DateTimeField(null=True)
    authority = m.CharField(max_length=200, blank=True)
    movement = m.OneToOneField(RiverMovement, on_delete=P, related_name="variance", null=True)
    outcome = m.CharField(max_length=24, blank=True)
    resolved = m.DateTimeField(null=True)
    closing = m.CharField(max_length=100, blank=True)
    resolution = m.CharField(max_length=300, blank=True)
    closed_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["load"], condition=~m.Q(state="rejected"), name="river_variance_current"
            ),
            m.UniqueConstraint(fields=["load", "reference"], name="river_variance_reference"),
        ]


class RiverReport(Reviewed):
    run = m.ForeignKey(RiverVoyage, on_delete=P, related_name="reports")
    message = m.CharField(max_length=6)
    section = m.PositiveIntegerField()
    usage = m.CharField(max_length=8)
    sender = m.CharField(max_length=25)
    receiver = m.CharField(max_length=25)
    sequence = m.PositiveIntegerField()
    function = m.CharField(max_length=2)
    previous = m.ForeignKey("self", on_delete=P, related_name="revisions", null=True)
    common = m.CharField(max_length=35)
    generated = m.DateTimeField()
    original = m.TextField()
    checksum = m.CharField(max_length=64)
    facts = m.JSONField()
    params = m.JSONField()
    snapshot = m.CharField(max_length=64)
    reviewed = m.DateTimeField(null=True)
    sent = m.DateTimeField(null=True)
    reference = m.CharField(max_length=100, blank=True)
    sent_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    dispatch = m.CharField(max_length=300, blank=True)
    received = m.DateTimeField(null=True)
    receipt = m.CharField(max_length=100, blank=True)
    received_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    response = m.TextField(blank=True)
    digest = m.CharField(max_length=64, blank=True)
    resolution = m.CharField(max_length=300, blank=True)
    outcome = m.CharField(max_length=2, blank=True)
    details = m.JSONField(default=dict)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["run", "message", "section", "usage", "receiver", "sequence"],
                name="river_report_edition",
            ),
            m.UniqueConstraint(
                fields=["run", "message", "section", "usage", "receiver"],
                condition=m.Q(state__in=("draft", "approved", "sent")),
                name="river_report_working",
            ),
            m.UniqueConstraint(
                fields=["run", "message", "section", "usage", "receiver"],
                condition=m.Q(state="accepted"),
                name="river_report_active",
            ),
            m.UniqueConstraint(
                fields=["workspace", "usage", "receiver", "receipt"],
                condition=~m.Q(receipt=""),
                name="river_report_response",
            ),
        ]

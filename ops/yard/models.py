# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..models import Customer, Membership, Numbered, Record
from ..road.models import RoadPlace
from ..supply.models import units

P = m.PROTECT


class Yard(Numbered):
    site = m.OneToOneField(RoadPlace, on_delete=P, related_name="yard")
    code = m.CharField(max_length=40)
    kind = m.CharField(max_length=16)
    operator = m.ForeignKey(Customer, null=True, on_delete=P, related_name="depots")
    services = m.JSONField()
    inbound = m.PositiveIntegerField()
    outbound = m.PositiveIntegerField()
    transfer = m.PositiveIntegerField()
    scale = m.PositiveIntegerField()
    early = m.PositiveIntegerField()
    late = m.PositiveIntegerField()
    state = m.CharField(max_length=16, default="active")
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "code"], name="yard_code"),
        ]


class YardGrant(Record):
    yard = m.ForeignKey(Yard, on_delete=P, related_name="grants")
    clerk = m.ForeignKey(Membership, on_delete=P, related_name="yards")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)
    ended = m.DateTimeField(null=True)
    ended_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    reason = m.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["yard", "clerk"], condition=m.Q(ended__isnull=True), name="yard_grant_open"
            )
        ]


class YardPoint(Numbered):
    yard = m.ForeignKey(Yard, on_delete=P, related_name="points")
    code = m.CharField(max_length=40)
    area = m.CharField(max_length=40)
    kind = m.CharField(max_length=16)
    direction = m.CharField(max_length=8)
    bay = m.PositiveIntegerField(null=True)
    row = m.PositiveIntegerField(null=True)
    tier = m.PositiveIntegerField(null=True)
    height = units(null=True)
    gross = units()
    classes = m.JSONField()
    equipment = m.JSONField()
    categories = m.JSONField()
    plugged = m.BooleanField(default=False)
    priority = m.PositiveIntegerField()
    state = m.CharField(max_length=16, default="active")
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        indexes = [m.Index(fields=["yard", "kind", "state"])]
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["yard", "code"], name="yard_point_code"),
            m.UniqueConstraint(
                fields=["yard", "area", "bay", "row", "tier"],
                condition=m.Q(kind="stack"),
                name="yard_coordinates",
            ),
        ]


class YardBlock(Record):
    point = m.ForeignKey(YardPoint, on_delete=P, related_name="blocks")
    start = m.DateTimeField()
    end = m.DateTimeField()
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)
    revoked = m.DateTimeField(null=True)
    revoked_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)

    class Meta:
        indexes = [m.Index(fields=["point", "start", "end"])]
        constraints = [
            m.CheckConstraint(condition=m.Q(start__lt=m.F("end")), name="yard_block_interval")
        ]


class YardVisit(Numbered):
    yard = m.ForeignKey(Yard, on_delete=P, related_name="visits")
    customer = m.ForeignKey(Customer, on_delete=P, related_name="yard_orders")
    carrier = m.ForeignKey(Customer, on_delete=P, related_name="yard_trips", null=True)
    order = m.ForeignKey("ops.RoadOrder", on_delete=P, related_name="appointments", null=True)
    shipment = m.ForeignKey("ops.Shipment", on_delete=P, related_name="yard_visits", null=True)
    reference = m.CharField(max_length=100)
    driver = m.CharField(max_length=60)
    plate = m.CharField(max_length=60)
    trailer = m.CharField(max_length=60, blank=True)
    driver_key = m.CharField(max_length=60)
    plate_key = m.CharField(max_length=60)
    trailer_key = m.CharField(max_length=60, blank=True)
    service = m.CharField(max_length=16)
    vehicle = m.CharField(max_length=16)
    height = units()
    gross = units()
    cargo = units(default=0)
    category = m.CharField(max_length=24)
    equipment = m.CharField(max_length=12, blank=True)
    box = m.CharField(max_length=11, blank=True)
    powered = m.BooleanField(default=False)
    weighing = m.CharField(max_length=8)
    duration = m.PositiveIntegerField()
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    revision = m.PositiveIntegerField(default=1)
    start = m.DateTimeField()
    end = m.DateTimeField()
    state = m.CharField(max_length=16, default="booked")
    reason = m.CharField(max_length=300, blank=True)
    evidence = m.CharField(max_length=300)
    arrived = m.DateTimeField(null=True)
    entered = m.DateTimeField(null=True)
    departed = m.DateTimeField(null=True)
    last_at = m.DateTimeField(null=True)
    measured = m.PositiveIntegerField(null=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["yard", "customer", "reference"],
                condition=~m.Q(state__in=("cancelled", "missed")),
                name="yard_visit_reference",
            ),
            m.CheckConstraint(condition=m.Q(end__gt=m.F("start")), name="yard_visit_order"),
        ]
        indexes = [
            m.Index(fields=["workspace", "start", "end"]),
            m.Index(fields=["yard", "state", "start"]),
            m.Index(fields=["workspace", "plate_key"]),
            m.Index(fields=["workspace", "driver_key"]),
        ]


class YardPlan(Record):
    visit = m.ForeignKey(YardVisit, on_delete=P, related_name="plans")
    revision = m.PositiveIntegerField()
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    policy = m.CharField(max_length=16)
    earliest = m.DateTimeField()
    latest = m.DateTimeField()
    duration = m.PositiveIntegerField()
    samples = m.PositiveIntegerField()
    estimate = m.PositiveIntegerField(null=True)
    snapshot = m.CharField(max_length=64)
    evidence = m.CharField(max_length=300)
    state = m.CharField(max_length=16, default="current")
    reason = m.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["visit", "revision"], name="yard_plan_revision"),
            m.UniqueConstraint(
                fields=["visit"], condition=m.Q(state="current"), name="yard_plan_one"
            ),
        ]


class YardSpan(Record):
    plan = m.ForeignKey(YardPlan, on_delete=P, related_name="spans")
    point = m.ForeignKey(YardPoint, on_delete=P, related_name="spans")
    sequence = m.PositiveIntegerField()
    phase = m.CharField(max_length=16)
    start = m.DateTimeField()
    end = m.DateTimeField()
    held = m.BooleanField(default=True)
    began = m.DateTimeField(null=True)
    completed = m.DateTimeField(null=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["plan", "sequence"], name="yard_span_sequence"),
            m.CheckConstraint(condition=m.Q(end__gt=m.F("start")), name="yard_span_interval"),
        ]
        indexes = [m.Index(fields=["point", "held", "start", "end"])]


class YardEvent(Numbered):
    visit = m.ForeignKey(YardVisit, on_delete=P, related_name="events")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    revision = m.PositiveIntegerField()
    kind = m.CharField(max_length=20)
    at = m.DateTimeField()
    reference = m.CharField(max_length=100, blank=True)
    evidence = m.CharField(max_length=300)
    details = m.JSONField(default=dict)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["visit", "kind", "reference"],
                condition=~m.Q(reference=""),
                name="yard_event_receipt",
            ),
        ]


class YardUse(Record):
    visit = m.ForeignKey(YardVisit, on_delete=P, related_name="uses")
    span = m.OneToOneField(YardSpan, on_delete=P, related_name="actual", null=True)
    point = m.ForeignKey(YardPoint, on_delete=P, related_name="uses")
    began = m.DateTimeField()
    completed = m.DateTimeField(null=True)
    opened = m.OneToOneField(YardEvent, on_delete=P, related_name="+")
    closed = m.OneToOneField(YardEvent, on_delete=P, related_name="+", null=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=[key], condition=m.Q(completed__isnull=True), name="yard_active_" + key
            )
            for key in ("visit", "point")
        ] + [
            m.CheckConstraint(condition=m.Q(completed__gte=m.F("began")), name="yard_use_interval")
        ]
        indexes = [m.Index(fields=["point", "began", "completed"])]


class YardTicket(Numbered):
    yard = m.ForeignKey(Yard, on_delete=P, related_name="tickets")
    use = m.ForeignKey(YardUse, on_delete=P, related_name="tickets")
    event = m.OneToOneField(YardEvent, on_delete=P, related_name="+")
    reference = m.CharField(max_length=100)
    gross = units()
    net = units(null=True)
    variance = units(null=True)
    state = m.CharField(max_length=20)
    reason = m.CharField(max_length=300, blank=True)
    decision = m.OneToOneField(YardEvent, on_delete=P, related_name="+", null=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["yard", "reference"], name="yard_ticket_ref"),
            m.CheckConstraint(condition=m.Q(gross__gt=0), name="yard_ticket_positive"),
        ]

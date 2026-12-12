# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..models import Customer, Membership, Numbered, Record
from ..sea.models import Booking

P = m.PROTECT
ACTIVE = ("wait", "standby", "accepted", "loaded", "unloaded", "delivered")
OCCUPIED = ("accepted", "loaded", "unloaded", "delivered")
RELEASED = ("void", "rolled", "declined")


class Voyage(Numbered):
    principal = m.ForeignKey(Customer, on_delete=P, related_name="voyages")
    line = m.CharField(max_length=100)
    schedule = m.CharField(max_length=60)
    vessel = m.CharField(max_length=100)
    registry = m.CharField(max_length=32)
    voyage = m.CharField(max_length=40)
    source = m.CharField(max_length=300)
    capacity = m.JSONField()
    overbook = m.PositiveSmallIntegerField(default=0)
    state = m.CharField(max_length=16, default="draft")
    template = m.ForeignKey("self", on_delete=P, null=True, related_name="derived")
    published_at = m.DateTimeField(null=True)
    edition = m.PositiveIntegerField(default=0)
    publication = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "line", "registry", "voyage"], name="liner_identity"
            ),
            m.CheckConstraint(condition=m.Q(overbook__lte=100), name="liner_overbooking_cap"),
        ]
        indexes = [m.Index(fields=["workspace", "state", "line"])]


class PortCall(Numbered):
    voyage = m.ForeignKey(Voyage, on_delete=P, related_name="calls")
    seq = m.PositiveSmallIntegerField()
    port = m.CharField(max_length=5)
    terminal = m.CharField(max_length=120)
    berth = m.CharField(max_length=80, blank=True)
    agent = m.ForeignKey(Customer, on_delete=P, related_name="port_calls")
    zone = m.CharField(max_length=80)
    eta = m.DateTimeField()
    etd = m.DateTimeField()
    cutoff = m.DateTimeField(null=True)
    state = m.CharField(max_length=16, default="planned")
    arrived = m.DateTimeField(null=True)
    alongside = m.DateTimeField(null=True)
    operations = m.DateTimeField(null=True)
    completed = m.DateTimeField(null=True)
    sailed = m.DateTimeField(null=True)

    class Meta(Numbered.Meta):
        ordering = ["seq"]
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["voyage", "seq"], name="port_call_sequence"),
            m.CheckConstraint(condition=m.Q(etd__gt=m.F("eta")), name="liner_call_dwell"),
        ]
        indexes = [m.Index(fields=["workspace", "port", "eta"])]


class PortChange(Record):
    voyage = m.ForeignKey(Voyage, on_delete=P, related_name="changes")
    actor = m.ForeignKey(Membership, on_delete=P)
    edition = m.PositiveIntegerField()
    action = m.CharField(max_length=30)
    evidence = m.CharField(max_length=300)
    schedule = m.JSONField()

    class Meta:
        ordering = ["-pk"]
        constraints = [m.UniqueConstraint(fields=["voyage", "edition"], name="voyage_edition")]


class SlotRule(Record):
    voyage = m.ForeignKey(Voyage, on_delete=P, related_name="limits")
    title = m.CharField(max_length=120)
    first = m.PositiveSmallIntegerField()
    last = m.PositiveSmallIntegerField()
    kind = m.CharField(max_length=16, blank=True)
    country = m.CharField(max_length=2, blank=True)
    port = m.CharField(max_length=5, blank=True)
    principal = m.ForeignKey(Customer, on_delete=P, related_name="capacity_rules", null=True)
    customer = m.ForeignKey(Customer, on_delete=P, related_name="carrier_limits", null=True)
    bounds = m.JSONField()
    evidence = m.CharField(max_length=300)
    retired = m.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            m.CheckConstraint(condition=m.Q(last__gt=m.F("first")), name="slot_range"),
            m.UniqueConstraint(
                fields=["voyage", "title"], condition=m.Q(retired=""), name="slot_rule_title"
            ),
        ]


class SpaceRequest(Numbered):
    voyage = m.ForeignKey(Voyage, on_delete=P, related_name="lots")
    principal = m.ForeignKey(Customer, on_delete=P, related_name="principal_space")
    customer = m.ForeignKey(Customer, on_delete=P, related_name="carrier_space")
    booking = m.ForeignKey(Booking, on_delete=P, related_name="allocations", null=True)
    prior = m.OneToOneField("self", on_delete=P, related_name="successor", null=True)
    source = m.CharField(max_length=120)
    origin = m.ForeignKey(PortCall, on_delete=P, related_name="loading")
    destination = m.ForeignKey(PortCall, on_delete=P, related_name="discharging")
    equipment = m.CharField(max_length=8)
    kind = m.CharField(max_length=16)
    category = m.CharField(max_length=16)
    quantity = m.PositiveIntegerField()
    goods = m.CharField(max_length=200)
    demand = m.JSONField()
    special = m.CharField(max_length=300, blank=True)
    evidence = m.CharField(max_length=300)
    priority = m.PositiveSmallIntegerField(default=2)
    ready = m.DateTimeField()
    state = m.CharField(max_length=16, default="wait")
    authority = m.CharField(max_length=300, blank=True)
    reference = m.CharField(max_length=80, blank=True)
    bill = m.CharField(max_length=48, blank=True)
    identifiers = m.JSONField(default=list)
    updated_by = m.ForeignKey(Membership, on_delete=P, related_name="+")
    issues = m.JSONField(default=list)
    recheck = m.BooleanField(default=False)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["voyage", "source"], condition=m.Q(state__in=ACTIVE), name="space_source"
            ),
            m.UniqueConstraint(
                fields=["booking"], condition=m.Q(state__in=ACTIVE), name="one_carrier_space"
            ),
            m.UniqueConstraint(
                fields=["voyage", "reference"],
                condition=m.Q(state__in=OCCUPIED) & ~m.Q(reference=""),
                name="space_confirmation",
            ),
            m.CheckConstraint(
                condition=~m.Q(origin=m.F("destination")) & m.Q(quantity__gt=0), name="space_leg"
            ),
        ]
        indexes = [m.Index(fields=["voyage", "state", "priority"])]


class SlotEvent(Record):
    lot = m.ForeignKey(SpaceRequest, on_delete=P, related_name="events")
    actor = m.ForeignKey(Membership, on_delete=P)
    action = m.CharField(max_length=24)
    state = m.CharField(max_length=16)
    details = m.JSONField(default=dict)
    evidence = m.CharField(max_length=300)

    class Meta:
        ordering = ["pk"]


class VisitService(Record):
    call = m.ForeignKey(PortCall, on_delete=P, related_name="services")
    name = m.CharField(max_length=120)
    vendor = m.ForeignKey(Customer, on_delete=P, related_name="port_services")
    reference = m.CharField(max_length=100)
    state = m.CharField(max_length=16, default="ordered")
    started = m.DateTimeField(null=True)
    finished = m.DateTimeField(null=True)
    evidence = m.CharField(max_length=300)
    receipt = m.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [m.UniqueConstraint(fields=["call", "reference"], name="visit_service_ref")]


class CallLog(Record):
    call = m.ForeignKey(PortCall, on_delete=P, related_name="log")
    service = m.ForeignKey(VisitService, on_delete=P, related_name="log", null=True)
    event = m.CharField(max_length=24)
    timing = m.CharField(max_length=16)
    at = m.DateTimeField()
    source = m.CharField(max_length=120)
    evidence = m.CharField(max_length=300)
    actor = m.ForeignKey(Membership, on_delete=P)

    class Meta:
        ordering = ["-pk"]
        indexes = [m.Index(fields=["call", "event", "timing"])]


class PortStay(Record):
    call = m.ForeignKey(PortCall, on_delete=P, related_name="interruptions")
    reason = m.CharField(max_length=160)
    start = m.DateTimeField()
    end = m.DateTimeField()
    evidence = m.CharField(max_length=300)
    actor = m.ForeignKey(Membership, on_delete=P)

    class Meta:
        ordering = ["start"]
        constraints = [
            m.CheckConstraint(condition=m.Q(end__gt=m.F("start")), name="interrupt_interval")
        ]


class Tally(Record):
    call = m.ForeignKey(PortCall, on_delete=P, related_name="tallies")
    lot = m.ForeignKey(SpaceRequest, on_delete=P, related_name="tallies")
    stage = m.CharField(max_length=16)
    at = m.DateTimeField()
    counted = m.PositiveIntegerField()
    damaged = m.PositiveIntegerField()
    exceptions = m.CharField(max_length=300, blank=True)
    receiver = m.CharField(max_length=160)
    evidence = m.CharField(max_length=300)
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    resolution = m.CharField(max_length=300, blank=True)
    decided_by = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    decided_at = m.DateTimeField(null=True)

    class Meta:
        ordering = ["at", "pk"]
        constraints = [
            m.UniqueConstraint(fields=["lot", "stage"], name="carrier_tally_step"),
            m.CheckConstraint(
                condition=m.Q(damaged__lte=m.F("counted")), name="tally_damage_limit"
            ),
        ]


class PortManifest(Numbered):
    call = m.ForeignKey(PortCall, on_delete=P, related_name="manifests")
    flow = m.CharField(max_length=16)
    revision = m.PositiveIntegerField()
    state = m.CharField(max_length=16, default="draft")
    snapshot = m.JSONField()
    submitted_by = m.ForeignKey(Membership, on_delete=P, related_name="+")
    reviewer = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    authority = m.CharField(max_length=180)
    evidence = m.CharField(max_length=300)
    review = m.CharField(max_length=300, blank=True)
    sent = m.DateTimeField(null=True)
    reference = m.CharField(max_length=120, blank=True)
    transmission = m.CharField(max_length=300, blank=True)
    answered = m.DateTimeField(null=True)
    answer_ref = m.CharField(max_length=120, blank=True)
    reply = m.CharField(max_length=300, blank=True)
    withdrawal = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        ordering = ["-revision"]
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["call", "flow", "revision"], name="manifest_edition"),
            m.UniqueConstraint(
                fields=["call", "flow"],
                condition=m.Q(state__in=["draft", "approved", "pending"]),
                name="one_live_manifest",
            ),
        ]


class PortForecast(Record):
    call = m.ForeignKey(PortCall, on_delete=P, related_name="forecasts")
    forecast = m.JSONField()
    target = m.DateTimeField()
    chosen = m.CharField(max_length=16)
    basis = m.CharField(max_length=300)
    actor = m.ForeignKey(Membership, on_delete=P)
    model_error = m.IntegerField(null=True)
    chosen_error = m.IntegerField(null=True)
    measured = m.DateTimeField(null=True)

    class Meta:
        ordering = ["-pk"]

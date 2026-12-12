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

# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..controls.models import Reviewed
from ..models import Membership, Record, Shipment

P = m.PROTECT


def money(**kwargs):
    return m.DecimalField(max_digits=17, decimal_places=3, **kwargs)


class Guarantee(Reviewed):
    reference = m.CharField(max_length=100)
    kind = m.CharField(max_length=16)
    holder = m.CharField(max_length=160)
    holder_code = m.CharField(max_length=80)
    issuer = m.CharField(max_length=180)
    authority = m.CharField(max_length=140)
    countries = m.JSONField()
    modes = m.JSONField()
    program = m.CharField(max_length=12)
    currency = m.CharField(max_length=3)
    limit = money()
    valid_from = m.DateField()
    valid_until = m.DateField()
    source = m.CharField(max_length=500)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "reference"], name="guarantee_reference"),
        ]


class TransitMovement(Reviewed):
    guarantee = m.ForeignKey(Guarantee, on_delete=P, related_name="movements")
    prior = m.ForeignKey("self", null=True, on_delete=P, related_name="resubmissions")
    reference = m.CharField(max_length=100)
    mrn = m.CharField(max_length=100, blank=True)
    mode = m.CharField(max_length=12)
    phase = m.CharField(max_length=12)
    procedure = m.CharField(max_length=20)
    carrier = m.CharField(max_length=160)
    vehicle = m.CharField(max_length=120)
    origin = m.CharField(max_length=5)
    destination = m.CharField(max_length=5)
    departure_office = m.CharField(max_length=40)
    destination_office = m.CharField(max_length=40)
    stops = m.JSONField(default=list)
    seals = m.CharField(max_length=300, blank=True)
    exemption = m.CharField(max_length=300, blank=True)
    predecessor = m.CharField(max_length=160)
    arrival_due = m.DateTimeField()
    start = m.DateTimeField()
    arrival_office = m.CharField(max_length=40, blank=True)
    amount = money()
    basis = m.CharField(max_length=300)
    snapshot = m.JSONField()
    digest = m.CharField(max_length=64)
    last_at = m.DateTimeField(null=True)
    authorized_at = m.DateTimeField(null=True)
    departed_at = m.DateTimeField(null=True)
    arrived_at = m.DateTimeField(null=True)
    released_at = m.DateTimeField(null=True)
    discharged_at = m.DateTimeField(null=True)
    waived_at = m.DateTimeField(null=True)
    balance = money(default=0)
    claimed = money(default=0)
    settled_by = m.ForeignKey(Membership, null=True, on_delete=P, related_name="+")
    settlement = m.CharField(max_length=300, blank=True)
    blocked = m.BooleanField(default=False)
    issue = m.CharField(max_length=300, blank=True)

    class Meta(Reviewed.Meta):
        indexes = [m.Index(fields=["workspace", "state", "arrival_due"])]
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "reference"], name="transit_lrn"),
            m.UniqueConstraint(
                fields=["workspace", "mrn"], condition=~m.Q(mrn=""), name="transit_mrn"
            ),
            m.UniqueConstraint(
                fields=["prior"],
                condition=~m.Q(state__in=["void", "rejected"]),
                name="transit_one_successor",
            ),
        ]


class TransitCargo(Record):
    movement = m.ForeignKey(TransitMovement, on_delete=P, related_name="loads")
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="transit_loads")
    active = m.BooleanField(default=True)
    position = m.PositiveSmallIntegerField()
    packages = m.PositiveIntegerField()
    weight = m.DecimalField(max_digits=13, decimal_places=3)
    received = m.PositiveIntegerField(null=True)
    gross = m.DecimalField(max_digits=13, decimal_places=3, null=True)
    difference = m.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["position"]
        constraints = [
            m.UniqueConstraint(fields=["movement", "shipment"], name="transit_shipment_pair"),
            m.UniqueConstraint(
                fields=["shipment"], condition=m.Q(active=True), name="one_transit_load"
            ),
            m.UniqueConstraint(fields=["movement", "position"], name="transit_load_nr"),
        ]


class TransitEvent(Record):
    movement = m.ForeignKey(TransitMovement, on_delete=P, related_name="events")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    kind = m.CharField(max_length=20)
    at = m.DateTimeField()
    identifier = m.CharField(max_length=120)
    office = m.CharField(max_length=40, blank=True)
    reference = m.CharField(max_length=100, blank=True)
    evidence = m.CharField(max_length=300)
    detail = m.JSONField(default=dict)

    class Meta:
        ordering = ["pk"]
        constraints = [
            m.UniqueConstraint(fields=["movement", "identifier"], name="transit_event_id")
        ]


class GuaranteeEntry(Record):
    guarantee = m.ForeignKey(Guarantee, on_delete=P, related_name="ledger")
    movement = m.ForeignKey(TransitMovement, on_delete=P, related_name="postings")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    kind = m.CharField(max_length=16)
    reserved = money()
    consumed = money()
    available = money()
    evidence = m.CharField(max_length=300)

    class Meta:
        ordering = ["-pk"]

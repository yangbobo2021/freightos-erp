# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..models import Customer, Lane, Membership, Numbered, Rate, Record, Shipment

P = m.PROTECT


def capacity(**kwargs):
    return m.DecimalField(max_digits=16, decimal_places=3, **kwargs)


class WorkCalendar(Numbered):
    code = m.CharField(max_length=32)
    name = m.CharField(max_length=120)
    country = m.CharField(max_length=2)
    zone = m.CharField(max_length=80)
    weekdays = m.CharField(max_length=7)
    evidence = m.CharField(max_length=300)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "code"], name="calendar_code"),
        ]


class DayException(Record):
    calendar = m.ForeignKey(WorkCalendar, on_delete=P, related_name="exceptions")
    day = m.DateField()
    working = m.BooleanField()
    reason = m.CharField(max_length=180)
    actor = m.ForeignKey(Membership, on_delete=P)
    current = m.BooleanField(default=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["calendar", "day"], condition=m.Q(current=True), name="calendar_exception"
            )
        ]


class Allotment(Lane):
    reference = m.CharField(max_length=120)
    carrier = m.CharField(max_length=100)
    equipment = m.CharField(max_length=8)
    measure = m.CharField(max_length=12)
    divisor = m.PositiveIntegerField(default=6000)
    increment = capacity(default=1)
    total = capacity()
    start = m.DateField()
    end = m.DateField()
    delivery = m.ForeignKey(WorkCalendar, on_delete=P, related_name="arrivals")
    delivery_days = m.PositiveSmallIntegerField()
    evidence = m.CharField(max_length=300)
    state = m.CharField(max_length=12, default="active")

    class Meta(Lane.Meta):
        constraints = [
            *Lane.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "carrier", "reference", "start"], name="allotment_reference"
            ),
            m.CheckConstraint(
                condition=m.Q(total__gt=0, start__lte=m.F("end")), name="valid_allotment_dates"
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "origin", "destination"])]


class ServiceSegment(Record):
    pool = m.ForeignKey(Allotment, on_delete=P, related_name="segments")
    seq = m.PositiveSmallIntegerField()
    calendar = m.ForeignKey(WorkCalendar, on_delete=P, related_name="segments")
    mode = m.CharField(max_length=12)
    origin = m.CharField(max_length=5)
    destination = m.CharField(max_length=5)
    service = m.CharField(max_length=100)
    weekdays = m.CharField(max_length=7)
    preparation = m.PositiveSmallIntegerField()
    transit = m.PositiveSmallIntegerField()

    class Meta:
        ordering = ["seq"]
        constraints = [m.UniqueConstraint(fields=["pool", "seq"], name="allotment_sequence")]


class Quota(Numbered):
    pool = m.ForeignKey(Allotment, on_delete=P, related_name="quotas")
    customer = m.ForeignKey(Customer, on_delete=P, null=True, related_name="allocations")
    category = m.CharField(max_length=16)
    reserved = capacity()
    ceiling = capacity()
    terms = m.CharField(max_length=300)
    state = m.CharField(max_length=12, default="active")

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["pool", "customer", "category"],
                condition=m.Q(state="active", customer__isnull=False),
                name="one_quota_client",
            ),
            m.UniqueConstraint(
                fields=["pool", "category"],
                condition=m.Q(state="active", customer__isnull=True),
                name="one_quota_open",
            ),
            m.CheckConstraint(
                condition=m.Q(ceiling__gte=m.F("reserved"), reserved__gte=0, ceiling__gt=0),
                name="valid_quota",
            ),
        ]


class TariffRevision(Record):
    quota = m.ForeignKey(Quota, on_delete=P, related_name="tariffs")
    rate = m.OneToOneField(Rate, on_delete=P, related_name="agreement")
    seq = m.PositiveIntegerField()
    proposed_by = m.ForeignKey(Membership, on_delete=P, related_name="+")
    reviewed_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    evidence = m.CharField(max_length=300)
    review = m.CharField(max_length=300, blank=True)
    reviewed_at = m.DateTimeField(null=True)
    state = m.CharField(max_length=12, default="pending")
    extras = m.JSONField(default=list)

    class Meta:
        ordering = ["-seq"]
        constraints = [
            m.UniqueConstraint(fields=["quota", "seq"], name="one_quota_revision"),
            m.UniqueConstraint(
                fields=["quota", "state"],
                condition=m.Q(state__in=["active", "pending"]),
                name="one_live_tariff",
            ),
        ]


class AllocationPlan(Numbered):
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    strategy = m.CharField(max_length=16)
    currency = m.CharField(max_length=3)
    summary = m.JSONField()
    proposal = m.JSONField()
    digest = m.CharField(max_length=64)
    evidence = m.CharField(max_length=300)


class Draw(Numbered):
    plan = m.ForeignKey(AllocationPlan, on_delete=P, related_name="draws", null=True)
    tariff = m.ForeignKey(TariffRevision, on_delete=P, related_name="draws", null=True)
    quota = m.ForeignKey(Quota, on_delete=P, related_name="draws")
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="allotments")
    state = m.CharField(max_length=12, default="held")
    basis = m.JSONField()
    quantity = capacity()
    departure = m.DateField()
    arrival = m.DateField()
    evidence = m.CharField(max_length=300)
    release = m.CharField(max_length=400, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["shipment"],
                condition=~m.Q(state="released"),
                name="one_allotment_per_shipment",
            ),
            m.CheckConstraint(condition=m.Q(quantity__gt=0), name="positive_draw"),
        ]
        indexes = [m.Index(fields=["quota", "state", "departure"])]


class ProcurementCheck(Record):
    """One recorded decision per supplier within a draw. Bills remain separately reviewed."""

    draw = m.ForeignKey(Draw, on_delete=P, related_name="cost_checks")
    slot = m.PositiveSmallIntegerField()
    revision = m.PositiveIntegerField()
    active = m.BooleanField(default=True)
    supplier = m.CharField(max_length=160)
    currency = m.CharField(max_length=3)
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    added = m.BooleanField(default=False)
    evidence = m.CharField(max_length=300)
    basis = m.JSONField()
    original = m.JSONField()
    removed_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    removed_at = m.DateTimeField(null=True)
    reason = m.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["draw", "slot", "revision"], name="purchase_check_edition"),
            m.UniqueConstraint(
                fields=["draw", "slot"], condition=m.Q(active=True), name="purchase_check_current"
            ),
            m.CheckConstraint(
                condition=(
                    m.Q(active=True, removed_by__isnull=True, removed_at__isnull=True)
                    | m.Q(active=False, removed_by__isnull=False, removed_at__isnull=False)
                ),
                name="purchase_check_receipt",
            ),
        ]


class ProcurementLine(Record):
    decision = m.ForeignKey(ProcurementCheck, on_delete=P, related_name="lines")
    charge = m.ForeignKey("ops.Charge", on_delete=P, related_name="contract_costs")
    active = m.BooleanField(default=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["decision", "charge"], name="purchase_check_line"),
            m.UniqueConstraint(
                fields=["charge"], condition=m.Q(active=True), name="charge_one_carrier_draw"
            ),
        ]

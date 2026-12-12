# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..models import Customer, Membership, Numbered, Record, Shipment

P = m.PROTECT


def units(**kwargs):
    return m.DecimalField(max_digits=15, decimal_places=3, **kwargs)


class Product(Numbered):
    owner = m.ForeignKey(Customer, on_delete=P, related_name="products")
    sku = m.CharField(max_length=80)
    barcode = m.CharField(max_length=64, blank=True)
    name = m.CharField(max_length=175)
    country = m.CharField(max_length=2)
    hs_code = m.CharField(max_length=16, blank=True)
    category = m.CharField(max_length=16)
    uom = m.CharField(max_length=12)
    package = m.CharField(max_length=24)
    multiple = units()
    weight = m.DecimalField(max_digits=15, decimal_places=6)
    volume = m.DecimalField(max_digits=15, decimal_places=6)
    tracking = m.CharField(max_length=12)
    temperature_min = m.DecimalField(max_digits=6, decimal_places=2, null=True)
    temperature_max = m.DecimalField(max_digits=6, decimal_places=2, null=True)
    state = m.CharField(max_length=12, default="active")
    notes = m.TextField(blank=True, max_length=1000)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "owner", "sku"], name="sku_owner"),
            m.UniqueConstraint(
                fields=["workspace", "owner", "barcode"],
                condition=~m.Q(barcode=""),
                name="barcode_owner",
            ),
        ]


class TradeOrder(Numbered):
    kind = m.CharField(max_length=8)
    owner = m.ForeignKey(Customer, on_delete=P, related_name="owned_orders")
    buyer = m.ForeignKey(Customer, on_delete=P, related_name="purchases")
    seller = m.ForeignKey(Customer, on_delete=P, related_name="sales")
    channel = m.CharField(max_length=60)
    reference = m.CharField(max_length=120)
    origin = m.CharField(max_length=5)
    destination = m.CharField(max_length=5)
    incoterm = m.CharField(max_length=3)
    currency = m.CharField(max_length=3)
    placed = m.DateField()
    ready = m.DateField()
    due = m.DateField()
    state = m.CharField(max_length=16, default="review")
    revision = m.PositiveIntegerField(default=0)
    notes = m.TextField(max_length=1000, blank=True)
    closed = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "owner", "kind", "reference", "channel"], name="supply_ref"
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "ready", "due"])]


class OrderRevision(Record):
    order = m.ForeignKey(TradeOrder, on_delete=P, related_name="revisions")
    seq = m.PositiveIntegerField()
    ready = m.DateField()
    due = m.DateField()
    items = m.JSONField()
    reason = m.CharField(max_length=300)
    buyer_response = m.JSONField(default=dict)
    seller_response = m.JSONField(default=dict)
    actor = m.ForeignKey(Membership, on_delete=P)
    state = m.CharField(max_length=16, default="pending")

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["order", "seq"], name="order_revision_no"),
            m.UniqueConstraint(
                fields=["order"], condition=m.Q(state="pending"), name="pending_order_amendment"
            ),
        ]


class OrderLine(Record):
    order = m.ForeignKey(TradeOrder, on_delete=P, related_name="items")
    product = m.ForeignKey(Product, on_delete=P, related_name="items")
    line = m.CharField(max_length=24)
    quantity = units()
    price = m.DecimalField(max_digits=16, decimal_places=4)
    state = m.CharField(max_length=12, default="active")
    produced = units(default=0)
    ready = units(default=0)
    handed = units(default=0)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["order", "line"], name="one_line_ref"),
            m.CheckConstraint(
                condition=m.Q(
                    quantity__gte=m.F("produced"),
                    produced__gte=m.F("ready"),
                    ready__gte=m.F("handed"),
                ),
                name="production_sequence",
            ),
        ]


class Production(Record):
    line = m.ForeignKey(OrderLine, on_delete=P, related_name="events")
    phase = m.CharField(max_length=12)
    quantity = units()
    at = m.DateTimeField()
    reference = m.CharField(max_length=160)
    actor = m.ForeignKey(Membership, on_delete=P)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["line", "phase", "reference"], name="production_receipt")
        ]


class Dispatch(Numbered):
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="order_batches")
    owner = m.ForeignKey(Customer, on_delete=P)
    state = m.CharField(max_length=16, default="reserved")
    evidence = m.CharField(max_length=300)
    loaded = m.DateTimeField(null=True)
    loading_record = m.CharField(max_length=300, blank=True)
    variance = m.CharField(max_length=300, blank=True)
    auto_created = m.BooleanField(default=False)
    deadline = m.DateField()
    closure = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["shipment"], condition=~m.Q(state="void"), name="one_dispatch_per_job"
            ),
        ]


class Allocation(Record):
    dispatch = m.ForeignKey(Dispatch, on_delete=P, related_name="items")
    line = m.ForeignKey(OrderLine, on_delete=P, related_name="allocations")
    revision = m.PositiveIntegerField()
    quantity = units()
    actual = units(null=True)
    packages = m.PositiveIntegerField(null=True)
    weight = units(null=True)
    volume = units(null=True)
    reference = m.CharField(max_length=160, blank=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["dispatch", "line"], name="allocation_line"),
            m.CheckConstraint(
                condition=m.Q(actual__isnull=True)
                | m.Q(actual__lte=m.F("quantity"), actual__gte=0),
                name="loaded_within_requested",
            ),
        ]


class SupplyPlan(Numbered):
    product = m.ForeignKey(Product, on_delete=P, related_name="programs")
    seller = m.ForeignKey(Customer, on_delete=P, related_name="programs")
    channel = m.CharField(max_length=60)
    origin = m.CharField(max_length=5)
    destination = m.CharField(max_length=5)
    horizon = m.PositiveSmallIntegerField()
    lead = m.PositiveSmallIntegerField()
    minimum = units()
    maximum = units()
    capacity = units()
    state = m.CharField(max_length=16, default="collect")
    revision = m.PositiveIntegerField(default=0)
    terms = m.CharField(max_length=300)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["product", "channel"],
                condition=~m.Q(state="closed"),
                name="single_supply_channel",
            ),
            m.CheckConstraint(
                condition=m.Q(maximum__gt=m.F("minimum")), name="supply_limits_ordered"
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "channel"])]


class SalesObservation(Record):
    plan = m.ForeignKey(SupplyPlan, on_delete=P, related_name="signals")
    end = m.DateField()
    sold = units()
    source = m.CharField(max_length=160)
    actor = m.ForeignKey(Membership, on_delete=P)
    current = m.BooleanField(default=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["plan", "end"], condition=m.Q(current=True), name="sales_week_unique"
            )
        ]


class InventoryReading(Record):
    plan = m.ForeignKey(SupplyPlan, on_delete=P, related_name="readings")
    day = m.DateField()
    stock = units()
    external = units()
    held = units()
    source = m.CharField(max_length=300)
    actor = m.ForeignKey(Membership, on_delete=P)

    class Meta:
        indexes = [m.Index(fields=["plan", "-day", "-id"])]


class Forecast(Record):
    plan = m.ForeignKey(SupplyPlan, on_delete=P, related_name="forecasts")
    seq = m.PositiveIntegerField()
    state = m.CharField(max_length=16, default="proposed")
    by = m.ForeignKey(Membership, on_delete=P, related_name="+")
    reason = m.CharField(max_length=300)
    digest = m.CharField(max_length=64)
    basis = m.JSONField()
    periods = m.JSONField()
    channel_ack = m.JSONField(default=dict)
    seller_ack = m.JSONField(default=dict)
    approval = m.JSONField(default=dict)
    signed = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")

    class Meta:
        constraints = [m.UniqueConstraint(fields=["plan", "seq"], name="one_forecast_revision")]


class ForecastRelease(Record):
    forecast = m.ForeignKey(Forecast, on_delete=P, related_name="releases")
    order = m.OneToOneField(TradeOrder, on_delete=P, related_name="release")
    due = m.DateField()
    quantity = units()

    class Meta:
        constraints = [m.UniqueConstraint(fields=["forecast", "due"], name="single_period_release")]

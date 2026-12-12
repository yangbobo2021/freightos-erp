# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..bonded.models import BondLot, BondSite
from ..controls.models import Reviewed
from ..hubs.models import Station
from ..models import Customer, Membership, Numbered, Record
from ..supply.models import Product, units

P = m.PROTECT


class Warehouse(Numbered):
    code = m.CharField(max_length=32)
    name = m.CharField(max_length=160)
    kind = m.CharField(max_length=16)
    place = m.CharField(max_length=5)
    address = m.CharField(max_length=300)
    zone = m.CharField(max_length=64)
    gln = m.CharField(max_length=13, blank=True)
    station = m.ForeignKey(Station, null=True, on_delete=P, related_name="warehouses")
    bond = m.OneToOneField(BondSite, null=True, on_delete=P, related_name="warehouse")
    state = m.CharField(max_length=16, default="open")
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "code"], name="warehouse_code"),
            m.UniqueConstraint(
                fields=["workspace", "gln"], condition=~m.Q(gln=""), name="warehouse_location"
            ),
        ]


class StorageContract(Numbered):
    warehouse = m.ForeignKey(Warehouse, on_delete=P, related_name="contracts")
    owner = m.ForeignKey(Customer, on_delete=P, related_name="warehousing")
    reference = m.CharField(max_length=120)
    start = m.DateField()
    end = m.DateField(null=True)
    policy = m.CharField(max_length=16)
    min_days = m.PositiveIntegerField()
    inspect = m.BooleanField()
    weight = units(null=True)
    volume = units(null=True)
    terms = m.CharField(max_length=300)
    state = m.CharField(max_length=16, default="active")
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["warehouse", "owner"], condition=m.Q(state="active"), name="active_storage"
            ),
            m.UniqueConstraint(
                fields=["warehouse", "owner", "reference"], name="storage_reference"
            ),
        ]


class Bin(Numbered):
    warehouse = m.ForeignKey(Warehouse, on_delete=P, related_name="bins")
    code = m.CharField(max_length=60)
    zone = m.CharField(max_length=60)
    usage = m.CharField(max_length=16)
    aisle = m.PositiveIntegerField()
    bay = m.PositiveIntegerField()
    level = m.PositiveIntegerField()
    priority = m.PositiveIntegerField()
    weight = units()
    volume = units()
    max_skus = m.PositiveIntegerField()
    mixed = m.BooleanField()
    owner = m.ForeignKey(Customer, null=True, on_delete=P, related_name="bins")
    categories = m.JSONField(default=list)
    low = m.DecimalField(max_digits=6, decimal_places=2, null=True)
    high = m.DecimalField(max_digits=6, decimal_places=2, null=True)
    state = m.CharField(max_length=16, default="open")
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["warehouse", "code"], name="warehouse_bin"),
        ]
        indexes = [m.Index(fields=["warehouse", "usage", "state", "priority"])]


class StockLot(Numbered):
    contract = m.ForeignKey(StorageContract, on_delete=P, related_name="lots")
    product = m.ForeignKey(Product, on_delete=P, related_name="stock_lots")
    bond = m.ForeignKey(BondLot, null=True, on_delete=P, related_name="physical")
    batch = m.CharField(max_length=100, blank=True)
    serial = m.CharField(max_length=100, blank=True)
    expiry = m.DateField(null=True)
    manufactured = m.DateField(null=True)
    received = m.DateTimeField()
    last_at = m.DateTimeField()
    original = units()
    on_hand = units(default=0)
    state = m.CharField(max_length=16, default="active")
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["product", "serial"],
                condition=~m.Q(serial="") & ~m.Q(state="empty"),
                name="on_hand_serial",
            ),
            m.CheckConstraint(condition=m.Q(on_hand__gte=0), name="nonnegative_lot"),
        ]
        indexes = [
            m.Index(fields=["contract", "product", "expiry", "received"]),
            m.Index(fields=["workspace", "batch"]),
        ]


class StockPosition(Numbered):
    lot = m.ForeignKey(StockLot, on_delete=P, related_name="positions")
    bin = m.ForeignKey(Bin, on_delete=P, related_name="positions")
    condition = m.CharField(max_length=16)
    plate = m.CharField(max_length=80, blank=True)
    quantity = units(default=0)
    reserved = units(default=0)
    locked = m.BooleanField(default=False)
    last_at = m.DateTimeField()
    state = m.CharField(max_length=16, default="active")

    @property
    def available(self):
        return self.quantity - self.reserved

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["lot", "bin", "condition", "plate"], name="stock_place"),
            m.CheckConstraint(
                condition=m.Q(quantity__gte=m.F("reserved"), reserved__gte=0), name="stock_coverage"
            ),
        ]
        indexes = [
            m.Index(fields=["workspace", "state", "condition"]),
            m.Index(fields=["workspace", "plate"]),
            m.Index(fields=["bin", "state"]),
        ]


class StockEvent(Numbered):
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    warehouse = m.ForeignKey(Warehouse, on_delete=P, related_name="events")
    owner = m.ForeignKey(Customer, on_delete=P, related_name="stock_events")
    kind = m.CharField(max_length=20)
    at = m.DateTimeField()
    evidence = m.CharField(max_length=300)
    source = m.CharField(max_length=60)
    related = m.PositiveBigIntegerField()
    reference = m.CharField(max_length=120)

    class Meta(Numbered.Meta):
        indexes = [
            m.Index(fields=["warehouse", "owner", "at"]),
            m.Index(fields=["source", "related"]),
        ]


class StockPosting(Record):
    event = m.ForeignKey(StockEvent, on_delete=P, related_name="entries")
    position = m.ForeignKey(StockPosition, on_delete=P, related_name="entries")
    quantity = units()
    reservation = units()
    after = units()
    committed = units()

    class Meta:
        ordering = ["pk"]
        indexes = [m.Index(fields=["position", "id"])]


class StockOpening(Reviewed):
    contract = m.ForeignKey(StorageContract, on_delete=P, related_name="openings")
    reference = m.CharField(max_length=120)
    at = m.DateTimeField()
    items = m.JSONField()
    event = m.OneToOneField(StockEvent, null=True, on_delete=P, related_name="opening")

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["contract", "reference"],
                condition=~m.Q(state="rejected"),
                name="opening_ref",
            ),
        ]

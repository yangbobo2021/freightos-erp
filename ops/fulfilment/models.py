# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..models import Membership, Numbered, Record, Shipment
from ..supply.models import OrderLine, Product, TradeOrder, units
from ..warehouse.models import StockEvent, StockPosition, StorageContract

P = m.PROTECT


class Fulfilment(Numbered):
    contract = m.ForeignKey(StorageContract, on_delete=P, related_name="releases")
    sale = m.ForeignKey(TradeOrder, on_delete=P, related_name="releases", null=True)
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="releases", null=True)
    reference = m.CharField(max_length=120)
    channel = m.CharField(max_length=60)
    kind = m.CharField(max_length=16)
    priority = m.PositiveSmallIntegerField()
    recipient = m.CharField(max_length=180)
    destination = m.CharField(max_length=5)
    address = m.CharField(max_length=400)
    carrier = m.CharField(max_length=120)
    service = m.CharField(max_length=120)
    release_after = m.DateTimeField()
    due = m.DateTimeField()
    state = m.CharField(max_length=16, default="open")
    split_from = m.ForeignKey("self", on_delete=P, null=True, related_name="backorders")
    author = m.ForeignKey(Membership, on_delete=P)
    evidence = m.CharField(max_length=300)
    closure = m.CharField(max_length=300, blank=True)
    dispatched_at = m.DateTimeField(null=True)
    delivered_on = m.DateField(null=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["contract", "channel", "reference"],
                condition=~m.Q(state="void"),
                name="outward_source",
            ),
            m.UniqueConstraint(
                fields=["shipment"], condition=~m.Q(state="void"), name="one_release_per_job"
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "priority", "due"])]


class Demand(Record):
    order = m.ForeignKey(Fulfilment, on_delete=P, related_name="items")
    sale_line = m.ForeignKey(OrderLine, on_delete=P, null=True, related_name="demands")
    product = m.ForeignKey(Product, on_delete=P)
    line = m.CharField(max_length=24)
    requested = units()
    quantity = units()
    allocated = units(default=0)
    batch = m.CharField(max_length=100, blank=True)
    serial = m.CharField(max_length=100, blank=True)
    zone = m.CharField(max_length=60, blank=True)
    min_days = m.PositiveIntegerField(default=0)
    cases = m.BooleanField(default=False)
    single = m.BooleanField(default=False)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["order", "line"], name="demand_line"),
            m.CheckConstraint(
                condition=m.Q(
                    quantity__gte=m.F("allocated"),
                    allocated__gte=0,
                    requested__gte=m.F("quantity"),
                    requested__gt=0,
                ),
                name="demand_balance",
            ),
        ]


class AllocationRun(Record):
    order = m.ForeignKey(Fulfilment, on_delete=P, related_name="plans")
    event = m.OneToOneField(StockEvent, on_delete=P, null=True)
    actor = m.ForeignKey(Membership, on_delete=P)
    details = m.JSONField()
    snapshot = m.CharField(max_length=64)
    evidence = m.CharField(max_length=300)


class StockClaim(Record):
    demand = m.ForeignKey(Demand, on_delete=P, related_name="claims")
    plan = m.ForeignKey(AllocationRun, on_delete=P, related_name="claims")
    position = m.ForeignKey(StockPosition, on_delete=P, related_name="claims")
    quantity = units()
    state = m.CharField(max_length=16, default="reserved")
    reason = m.CharField(max_length=300, blank=True)

    class Meta:
        indexes = [m.Index(fields=["workspace", "state", "position"])]
        constraints = [
            m.CheckConstraint(condition=m.Q(quantity__gt=0), name="claim_positive"),
        ]


class PickWave(Numbered):
    contract = m.ForeignKey(StorageContract, on_delete=P, related_name="waves")
    pack = m.ForeignKey("ops.Bin", on_delete=P)
    worker = m.ForeignKey(Membership, on_delete=P, related_name="+")
    planner = m.ForeignKey(Membership, on_delete=P, related_name="+")
    strategy = m.CharField(max_length=12)
    zone = m.CharField(max_length=60, blank=True)
    cutoff = m.DateTimeField(null=True)
    weight = units()
    volume = units()
    max_orders = m.PositiveIntegerField()
    max_picks = m.PositiveIntegerField()
    state = m.CharField(max_length=16, default="open")
    plan = m.JSONField()
    snapshot = m.CharField(max_length=64)
    evidence = m.CharField(max_length=300)

    class Meta(Numbered.Meta):
        indexes = [m.Index(fields=["workspace", "worker", "state"])]


class PickTask(Record):
    wave = m.ForeignKey(PickWave, on_delete=P, related_name="steps")
    claim = m.ForeignKey(StockClaim, on_delete=P, related_name="steps")
    seq = m.PositiveIntegerField()
    quantity = units()
    picked = units(default=0)
    state = m.CharField(max_length=16, default="open")
    issue = m.CharField(max_length=300, blank=True)
    hold = m.ForeignKey("ops.StockRestriction", on_delete=P, null=True)
    decision = m.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["wave", "seq"], name="wave_sequence"),
            m.UniqueConstraint(
                fields=["claim"], condition=m.Q(state__in=("open", "issue")), name="active_pick"
            ),
            m.CheckConstraint(
                condition=m.Q(picked__gte=0, quantity__gt=0, quantity__gte=m.F("picked")),
                name="valid_pick",
            ),
        ]


class PickScan(Record):
    step = m.ForeignKey(PickTask, on_delete=P, related_name="scans")
    position = m.ForeignKey(StockPosition, on_delete=P, related_name="picked")
    order = m.ForeignKey(Fulfilment, on_delete=P, related_name="scans")
    quantity = units()
    packed = units(default=0)
    event = m.OneToOneField(StockEvent, on_delete=P, related_name="+")
    reversal = m.ForeignKey(StockEvent, on_delete=P, related_name="+", null=True)
    scan = m.CharField(max_length=250)
    deviation = m.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            m.CheckConstraint(
                condition=m.Q(packed__gte=0, quantity__gt=0, quantity__gte=m.F("packed")),
                name="valid_pick_scan",
            )
        ]

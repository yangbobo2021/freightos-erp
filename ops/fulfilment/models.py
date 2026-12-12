# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..controls.models import Reviewed
from ..models import Membership, Numbered, Record, Shipment
from ..supply.models import OrderLine, Product, TradeOrder, units
from ..warehouse.models import StockEvent, StockPosition, StorageContract

P = m.PROTECT


class Fulfilment(Numbered):
    exchange_for = m.ForeignKey(
        "ops.ReturnRequest", on_delete=P, null=True, related_name="replacements"
    )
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
    vehicle = m.CharField(max_length=100, blank=True)
    handover = m.CharField(max_length=120, blank=True)
    recipient_signer = m.CharField(max_length=150, blank=True)
    reviewer = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    checked_at = m.DateTimeField(null=True)
    review = m.CharField(max_length=300, blank=True)
    special = m.CharField(max_length=300, blank=True)
    dispatch_event = m.OneToOneField(StockEvent, on_delete=P, related_name="+", null=True)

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


class Dimensions(m.Model):
    length = m.PositiveIntegerField()
    width = m.PositiveIntegerField()
    height = m.PositiveIntegerField()

    @property
    def size(self):
        return self.length, self.width, self.height

    class Meta:
        abstract = True


class BoxType(Numbered, Dimensions):
    contract = m.ForeignKey(StorageContract, on_delete=P, related_name="boxes")
    code = m.CharField(max_length=48)
    kind = m.CharField(max_length=16)
    outer_length = m.PositiveIntegerField()
    outer_width = m.PositiveIntegerField()
    outer_height = m.PositiveIntegerField()
    tare = units()
    limit = units()
    mixed = m.BooleanField()
    state = m.CharField(max_length=12, default="active")
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)

    @property
    def outer(self):
        return self.outer_length, self.outer_width, self.outer_height

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["contract", "code"], condition=m.Q(state="active"), name="current_box"
            ),
        ]


class PackRule(Numbered, Dimensions):
    product = m.ForeignKey(Product, on_delete=P, related_name="pack_rules")
    content = units()
    rotation = m.CharField(max_length=12)
    stack = m.BooleanField()
    group = m.CharField(max_length=80, blank=True)
    state = m.CharField(max_length=12, default="active")
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["product"], condition=m.Q(state="active"), name="current_pack_rule"
            ),
        ]


class PackPlan(Record):
    order = m.ForeignKey(Fulfilment, on_delete=P, related_name="packing_plans")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    facts = m.JSONField()
    snapshot = m.CharField(max_length=64)
    strategy = m.CharField(max_length=16)
    evidence = m.CharField(max_length=300)
    state = m.CharField(max_length=12, default="active")
    reason = m.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["order"], condition=m.Q(state="active"), name="one_pack_plan"
            )
        ]


class Carton(Numbered):
    order = m.ForeignKey(Fulfilment, on_delete=P, related_name="cartons")
    plan = m.ForeignKey(PackPlan, on_delete=P, related_name="cartons")
    box = m.ForeignKey(BoxType, on_delete=P, related_name="cartons")
    seq = m.PositiveIntegerField()
    weight = m.DecimalField(max_digits=22, decimal_places=9)
    actual = units(null=True)
    station = m.ForeignKey("ops.Bin", null=True, on_delete=P, related_name="+")
    staged = m.ForeignKey("ops.Bin", null=True, on_delete=P, related_name="+")
    seal = m.CharField(max_length=100, blank=True)
    last_at = m.DateTimeField(null=True)
    gap = m.CharField(max_length=300, blank=True)
    sealed_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    state = m.CharField(max_length=12, default="open")

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["plan", "seq"], name="per_plan_carton"),
        ]


class CartonLine(Record):
    carton = m.ForeignKey(Carton, on_delete=P, related_name="items")
    scan = m.ForeignKey(PickScan, on_delete=P, related_name="carton_lines")
    rule = m.ForeignKey(PackRule, on_delete=P, related_name="+")
    quantity = units()
    packed = units(default=0)
    placement = m.JSONField()
    position = m.ForeignKey(StockPosition, on_delete=P, related_name="+", null=True)

    class Meta:
        constraints = [
            m.CheckConstraint(
                condition=m.Q(quantity__gt=0, packed__gte=0, quantity__gte=m.F("packed")),
                name="carton_units",
            ),
            m.UniqueConstraint(fields=["carton", "scan"], name="scan_per_carton"),
        ]


class CaseScan(Record):
    line = m.ForeignKey(CartonLine, on_delete=P, related_name="fills")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    event = m.OneToOneField(StockEvent, on_delete=P, related_name="+")
    scan = m.CharField(max_length=250)
    quantity = units()
    voided = m.ForeignKey(StockEvent, on_delete=P, related_name="+", null=True)


class DeliveryAction(Record):
    order = m.ForeignKey(Fulfilment, on_delete=P, related_name="shipping")
    carton = m.ForeignKey(Carton, on_delete=P, related_name="shipping", null=True)
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    at = m.DateTimeField()
    action = m.CharField(max_length=24)
    evidence = m.CharField(max_length=300)
    event = m.ForeignKey(StockEvent, on_delete=P, null=True, related_name="+")
    reference = m.CharField(max_length=300, blank=True)

    class Meta:
        indexes = [m.Index(fields=["workspace", "order", "action", "at"])]


class ReturnRequest(Reviewed):
    order = m.ForeignKey(Fulfilment, on_delete=P, related_name="returns")
    contract = m.ForeignKey(StorageContract, on_delete=P, related_name="returns")
    reference = m.CharField(max_length=100)
    remedy = m.CharField(max_length=12)
    cause = m.CharField(max_length=20)
    due = m.DateField()
    carrier = m.CharField(max_length=120, blank=True)
    tracking = m.CharField(max_length=120, blank=True)
    finalized = m.DateTimeField(null=True)
    finalizer = m.ForeignKey(Membership, null=True, on_delete=P, related_name="+")
    finding = m.CharField(max_length=300, blank=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "reference"], name="unique_return_request"),
        ]


class ReturnItem(Record):
    request = m.ForeignKey(ReturnRequest, on_delete=P, related_name="items")
    line = m.ForeignKey(CartonLine, on_delete=P, related_name="returns")
    quantity = units()
    received = units(default=0)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["request", "line"], name="return_carton_once"),
            m.CheckConstraint(
                condition=m.Q(quantity__gt=0, received__gte=0, quantity__gte=m.F("received")),
                name="return_bounds",
            ),
        ]


class ReturnIntake(Numbered):
    item = m.ForeignKey(ReturnItem, on_delete=P, related_name="receipts")
    position = m.OneToOneField(StockPosition, on_delete=P, related_name="returned")
    event = m.OneToOneField(StockEvent, on_delete=P, related_name="+")
    reference = m.CharField(max_length=100)
    scan = m.CharField(max_length=250)
    quantity = units()
    graded = units(default=0)
    temperature = m.DecimalField(max_digits=7, decimal_places=2, null=True)
    flags = m.JSONField()
    note = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["item", "reference"], name="return_receipt_once"),
            m.CheckConstraint(
                condition=m.Q(quantity__gt=0, graded__gte=0, quantity__gte=m.F("graded")),
                name="grading_bounds",
            ),
        ]


class ReturnGrade(Numbered):
    receipt = m.ForeignKey(ReturnIntake, on_delete=P, related_name="grades")
    position = m.ForeignKey(StockPosition, on_delete=P, related_name="+")
    quantity = units()
    eligible = m.BooleanField()
    grade = m.CharField(max_length=16)
    suggestion = m.JSONField()
    event = m.OneToOneField(StockEvent, on_delete=P, related_name="+")
    resolution = m.CharField(max_length=16, blank=True)
    trace = m.CharField(max_length=100, blank=True)
    final = m.OneToOneField(StockEvent, null=True, on_delete=P, related_name="+")
    target = m.ForeignKey(StockPosition, null=True, on_delete=P, related_name="+")


class RefundReview(Reviewed):
    request = m.ForeignKey(ReturnRequest, on_delete=P, related_name="refunds")
    currency = m.CharField(max_length=3)
    amount = m.DecimalField(max_digits=17, decimal_places=3)
    original = m.CharField(max_length=100)
    basis = m.JSONField()
    reference = m.CharField(max_length=100, blank=True)
    reconciled = m.DateTimeField(null=True)
    receipt = m.CharField(max_length=300, blank=True)
    operator = m.ForeignKey(Membership, null=True, on_delete=P, related_name="+")

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["request"],
                condition=~m.Q(state__in=["declined", "void"]),
                name="one_refund",
            ),
            m.UniqueConstraint(
                fields=["workspace", "reference"],
                condition=~m.Q(reference=""),
                name="one_refund_source",
            ),
            m.CheckConstraint(condition=m.Q(amount__gt=0), name="positive_refund"),
        ]

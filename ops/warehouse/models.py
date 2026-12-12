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
    gln_extension = m.CharField(max_length=20, blank=True)
    counting = m.BooleanField(default=False)
    expected = m.OneToOneField(
        "ops.HandlingJob", null=True, on_delete=P, related_name="assigned_bin"
    )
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
            m.UniqueConstraint(
                fields=["warehouse", "gln_extension"],
                condition=~m.Q(gln_extension=""),
                name="bin_extension",
            ),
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


class InboundNotice(Reviewed):
    contract = m.ForeignKey(StorageContract, on_delete=P, related_name="notices")
    shipment = m.ForeignKey("ops.Shipment", null=True, on_delete=P, related_name="notices_in")
    reference = m.CharField(max_length=120)
    vendor = m.CharField(max_length=180)
    carrier = m.CharField(max_length=160)
    expected = m.DateTimeField()
    until = m.DateTimeField()
    dock = m.CharField(max_length=60, blank=True)
    arrived = m.DateTimeField(null=True)
    vehicle = m.CharField(max_length=120, blank=True)
    arrival = m.CharField(max_length=300, blank=True)
    close_reason = m.CharField(max_length=300, blank=True)
    closer = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    last_at = m.DateTimeField(null=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(fields=["contract", "reference"], name="notice_ref"),
        ]
        indexes = [m.Index(fields=["workspace", "state", "expected"])]


class NoticeLine(Record):
    notice = m.ForeignKey(InboundNotice, on_delete=P, related_name="items")
    product = m.ForeignKey(Product, on_delete=P, related_name="inbound")
    allocation = m.ForeignKey("ops.Allocation", on_delete=P, null=True, related_name="asns")
    line = m.CharField(max_length=32)
    quantity = units()
    batch = m.CharField(max_length=100, blank=True)
    received = units(default=0)

    class Meta:
        ordering = ["pk"]
        constraints = [m.UniqueConstraint(fields=["notice", "line"], name="notice_item")]


class GoodsReceipt(Numbered):
    line = m.ForeignKey(NoticeLine, on_delete=P, related_name="receipts")
    lot = m.OneToOneField(StockLot, on_delete=P, related_name="intake")
    receiver = m.ForeignKey(Membership, on_delete=P, related_name="+")
    position = m.ForeignKey(StockPosition, on_delete=P, related_name="receipts", null=True)
    reference = m.CharField(max_length=120)
    at = m.DateTimeField()
    scan = m.CharField(max_length=180)
    temperature = m.DecimalField(max_digits=6, decimal_places=2, null=True)
    variance = m.CharField(max_length=300, blank=True)
    evidence = m.CharField(max_length=300)
    flags = m.JSONField(default=list)
    quantity = units()
    accepted = units(default=0)
    rejected = units(default=0)
    stowed = units(default=0)
    inspector = m.ForeignKey(Membership, null=True, on_delete=P, related_name="+")
    inspected = m.DateTimeField(null=True)
    result = m.CharField(max_length=300, blank=True)
    state = m.CharField(max_length=16, default="pending")

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["line", "reference"], name="receipt_tally"),
            m.CheckConstraint(
                condition=m.Q(
                    accepted__gte=m.F("stowed"),
                    rejected__gte=0,
                    stowed__gte=0,
                    quantity__gte=m.F("accepted") + m.F("rejected"),
                ),
                name="quality_balance",
            ),
        ]


class PutawayRecord(Record):
    receipt = m.ForeignKey(GoodsReceipt, on_delete=P, related_name="putaways")
    event = m.OneToOneField(StockEvent, on_delete=P, related_name="putaway")
    method = m.CharField(max_length=16)
    recommendation = m.JSONField(default=list)
    actual = m.JSONField()
    revised = m.BooleanField(default=False)
    reason = m.CharField(max_length=300, blank=True)


class StockRestriction(Reviewed):
    origin = m.ForeignKey(StockLot, on_delete=P, related_name="restrictions")
    product = m.ForeignKey(Product, on_delete=P, related_name="restrictions")
    batch = m.CharField(max_length=100, blank=True)
    scope = m.CharField(max_length=16)
    reference = m.CharField(max_length=120)
    started = m.DateTimeField()
    closed = m.DateTimeField(null=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "reference"], name="recall_ref"),
        ]
        indexes = [m.Index(fields=["workspace", "product", "state"])]


class RestrictedLot(Record):
    restriction = m.ForeignKey(StockRestriction, on_delete=P, related_name="affected")
    lot = m.ForeignKey(StockLot, on_delete=P, related_name="restrictions_applied")
    quantity = units()

    class Meta:
        constraints = [m.UniqueConstraint(fields=["restriction", "lot"], name="recall_lot")]


class StockTransfer(Numbered):
    contract = m.ForeignKey(StorageContract, on_delete=P, related_name="outward")
    target = m.ForeignKey(StorageContract, null=True, on_delete=P, related_name="transfers_in")
    move = m.ForeignKey("ops.BondMove", null=True, on_delete=P, related_name="stock_orders")
    transit = m.ForeignKey(Bin, null=True, on_delete=P, related_name="in_transit")
    notice = m.OneToOneField(InboundNotice, null=True, on_delete=P, related_name="transfer")
    reference = m.CharField(max_length=120)
    carrier = m.CharField(max_length=180)
    vehicle = m.CharField(max_length=120, blank=True)
    kind = m.CharField(max_length=16)
    due = m.DateTimeField(null=True)
    state = m.CharField(max_length=16, default="reserved")
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    dispatched = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    sent = m.DateTimeField(null=True)
    finished = m.DateTimeField(null=True)
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "reference"], name="stock_transfer_ref"),
            m.UniqueConstraint(
                fields=["move"], condition=~m.Q(state="void"), name="one_bond_transfer"
            ),
        ]


class TransferItem(Record):
    transfer = m.ForeignKey(StockTransfer, on_delete=P, related_name="items")
    position = m.ForeignKey(StockPosition, on_delete=P, related_name="transfers")
    away = m.ForeignKey(StockPosition, null=True, on_delete=P, related_name="outstanding")
    intake = m.OneToOneField(NoticeLine, null=True, on_delete=P, related_name="transfer_item")
    quantity = units()
    received = units(default=0)
    lost = units(default=0)
    scan = m.CharField(max_length=180, blank=True)
    shortfall = m.CharField(max_length=300, blank=True)
    approver = m.ForeignKey(Membership, null=True, on_delete=P, related_name="+")

    @property
    def remaining(self):
        return self.quantity - self.received - self.lost

    class Meta:
        ordering = ["pk"]
        constraints = [
            m.UniqueConstraint(fields=["transfer", "position"], name="transfer_source_once"),
            m.CheckConstraint(
                condition=m.Q(
                    received__gte=0, lost__gte=0, quantity__gte=m.F("received") + m.F("lost")
                ),
                name="transfer_capacity",
            ),
        ]


class Relay(Numbered):
    warehouse = m.ForeignKey(Warehouse, on_delete=P, related_name="relays")
    passage = m.OneToOneField("ops.Passage", on_delete=P, related_name="relay")
    state = m.CharField(max_length=16, default="expected")
    last_at = m.DateTimeField()
    tally = m.CharField(max_length=300, blank=True)
    forward = m.ForeignKey("ops.Passage", on_delete=P, related_name="received_relays", null=True)
    completed = m.DateTimeField(null=True)

    class Meta(Numbered.Meta):
        indexes = [m.Index(fields=["workspace", "state", "last_at"])]


class RelayPiece(Numbered):
    relay = m.ForeignKey(Relay, on_delete=P, related_name="pieces")
    mark = m.ForeignKey("ops.HandOff", on_delete=P, related_name="labels")
    origin = m.ForeignKey("self", null=True, on_delete=P, related_name="children")
    tag = m.CharField(max_length=80)
    group = m.CharField(max_length=80, blank=True)
    bin = m.ForeignKey(Bin, on_delete=P, related_name="relayed")
    packages = m.PositiveIntegerField()
    weight = units()
    volume = units()
    condition = m.CharField(max_length=300, blank=True)
    reported_by = m.ForeignKey(Membership, null=True, on_delete=P, related_name="+")
    last_at = m.DateTimeField()
    state = m.CharField(max_length=16, default="stored")
    outbound = m.ForeignKey("ops.Passage", null=True, on_delete=P, related_name="relay_loads")

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "tag"],
                condition=~m.Q(state__in=["split", "sent", "void"]),
                name="relay_live_label",
            ),
            m.UniqueConstraint(
                fields=["relay", "tag"], condition=~m.Q(state="void"), name="relay_label"
            ),
        ]
        indexes = [
            m.Index(fields=["workspace", "group", "state"]),
            m.Index(fields=["bin", "state"]),
        ]


class RelayEvent(Record):
    piece = m.ForeignKey(RelayPiece, on_delete=P, related_name="events")
    kind = m.CharField(max_length=20)
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    at = m.DateTimeField()
    bin = m.ForeignKey(Bin, on_delete=P)
    tag = m.CharField(max_length=80)
    group = m.CharField(max_length=80, blank=True)
    outbound = m.ForeignKey("ops.Passage", null=True, on_delete=P)
    evidence = m.CharField(max_length=300)

    class Meta:
        ordering = ["pk"]


class CrossDock(Record):
    receipt = m.ForeignKey(GoodsReceipt, on_delete=P, related_name="crossings")
    demand = m.ForeignKey("ops.Demand", on_delete=P, related_name="crossings")
    event = m.OneToOneField(StockEvent, on_delete=P, related_name="+")
    position = m.ForeignKey(StockPosition, on_delete=P, related_name="+")
    claim = m.OneToOneField("ops.StockClaim", on_delete=P, related_name="crossing")
    scan = m.CharField(max_length=250)
    quantity = units()


class PickFace(Numbered):
    contract = m.ForeignKey(StorageContract, on_delete=P, related_name="faces")
    product = m.ForeignKey(Product, on_delete=P, related_name="faces")
    bin = m.ForeignKey(Bin, on_delete=P, related_name="faces")
    minimum = units()
    target = units()
    cover = m.PositiveSmallIntegerField()
    cases = m.BooleanField()
    state = m.CharField(max_length=16, default="active")
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["contract", "product", "bin"],
                condition=m.Q(state="active"),
                name="active_pick_face",
            ),
            m.CheckConstraint(
                condition=m.Q(target__gt=m.F("minimum"), minimum__gte=0), name="face_bounds"
            ),
        ]


class RestockMove(Record):
    face = m.ForeignKey(PickFace, on_delete=P, related_name="moves")
    event = m.OneToOneField(StockEvent, on_delete=P)
    proposed = m.JSONField()
    origin = m.ForeignKey(StockPosition, on_delete=P, related_name="+")
    destination = m.ForeignKey(StockPosition, on_delete=P, related_name="+")
    scan = m.CharField(max_length=250)
    quantity = units()
    reason = m.CharField(max_length=300, blank=True)


class CountBook(Numbered):
    notice = m.OneToOneField(InboundNotice, on_delete=P, null=True)
    contract = m.ForeignKey(StorageContract, on_delete=P, related_name="counts")
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    worker = m.ForeignKey(Membership, on_delete=P, related_name="+")
    due = m.DateField()
    evidence = m.CharField(max_length=300)
    scores = m.JSONField()
    state = m.CharField(max_length=12, default="open")
    reviewer = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    review = m.CharField(max_length=300, blank=True)
    reviewed = m.DateTimeField(null=True)
    event = m.OneToOneField(StockEvent, on_delete=P, null=True)

    class Meta(Numbered.Meta):
        indexes = [m.Index(fields=["workspace", "worker", "state"])]


class CountSlot(Record):
    book = m.ForeignKey(CountBook, on_delete=P, related_name="slots")
    bin = m.ForeignKey(Bin, on_delete=P, related_name="count_slots")
    live = m.BooleanField(default=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["bin"], condition=m.Q(live=True), name="slot_count_lock")
        ]


class CountEntry(Record):
    book = m.ForeignKey(CountBook, on_delete=P, related_name="entries")
    position = m.ForeignKey(StockPosition, on_delete=P, related_name="counts")
    expected = units()
    actual = units(null=True)

    class Meta:
        constraints = [m.UniqueConstraint(fields=["book", "position"], name="one_count_entry")]


class CountRound(Record):
    book = m.ForeignKey(CountBook, on_delete=P, related_name="rounds")
    operator = m.ForeignKey(Membership, on_delete=P, related_name="+")
    seq = m.PositiveIntegerField()
    at = m.DateTimeField()
    values = m.JSONField()
    found = m.JSONField()
    evidence = m.CharField(max_length=300)

    class Meta:
        constraints = [m.UniqueConstraint(fields=["book", "seq"], name="one_round_seq")]


class MaterialBill(Reviewed):
    product = m.ForeignKey(Product, on_delete=P, related_name="recipes")
    code = m.CharField(max_length=64)
    edition = m.CharField(max_length=32)
    kind = m.CharField(max_length=16)
    quantity = units()
    reversible = m.BooleanField()
    instructions = m.CharField(max_length=1000)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(fields=["product", "code", "edition"], name="bom_revision"),
            m.UniqueConstraint(
                fields=["product", "code"], condition=m.Q(state="active"), name="bom_active"
            ),
        ]


class MaterialPart(Record):
    recipe = m.ForeignKey(MaterialBill, on_delete=P, related_name="parts")
    product = m.ForeignKey(Product, on_delete=P, related_name="components")
    quantity = units()

    class Meta:
        constraints = [m.UniqueConstraint(fields=["recipe", "product"], name="recipe_input")]


class KitOrder(Reviewed):
    contract = m.ForeignKey(StorageContract, on_delete=P, related_name="assembly_orders")
    recipe = m.ForeignKey(MaterialBill, on_delete=P, related_name="orders")
    operation = m.CharField(max_length=12)
    station = m.ForeignKey(Bin, on_delete=P, related_name="+")
    reference = m.CharField(max_length=120)
    runs = m.PositiveIntegerField()
    due = m.DateField()
    inputs = m.JSONField()
    started = m.DateTimeField(null=True)
    completed = m.DateTimeField(null=True)
    released = m.DateTimeField(null=True)
    operator = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    finisher = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    notes = m.CharField(max_length=300, blank=True)
    loss = m.CharField(max_length=300, blank=True)
    minutes = m.PositiveIntegerField(default=0)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["contract", "reference"], condition=~m.Q(state="void"), name="kit_order_ref"
            ),
        ]


class KitInput(Record):
    order = m.ForeignKey(KitOrder, on_delete=P, related_name="materials")
    position = m.ForeignKey(StockPosition, on_delete=P, related_name="kit_inputs")
    work = m.ForeignKey(StockPosition, on_delete=P, null=True, related_name="+")
    quantity = units()
    scan = m.CharField(max_length=250, blank=True)


class KitOutput(Record):
    order = m.ForeignKey(KitOrder, on_delete=P, related_name="results")
    lot = m.OneToOneField(StockLot, on_delete=P, related_name="kit_output")
    position = m.ForeignKey(StockPosition, on_delete=P, related_name="+")
    quantity = units()
    outcome = m.CharField(max_length=12, blank=True)
    target = m.ForeignKey(StockPosition, on_delete=P, null=True, related_name="+")


class LotLink(Record):
    origin = m.ForeignKey(StockLot, on_delete=P, related_name="descendants")
    result = m.ForeignKey(StockLot, on_delete=P, related_name="ancestors")
    source = m.CharField(max_length=64)
    related = m.PositiveBigIntegerField()
    reference = m.CharField(max_length=64)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["origin", "result"], name="lot_relation"),
            m.CheckConstraint(condition=~m.Q(origin=m.F("result")), name="separate_lots"),
        ]


class StorageTariff(Reviewed):
    contract = m.ForeignKey(StorageContract, on_delete=P, related_name="tariffs")
    reference = m.CharField(max_length=100)
    start = m.DateField()
    end = m.DateField()
    currency = m.CharField(max_length=3)
    minimum = m.DecimalField(max_digits=17, decimal_places=3)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(fields=["contract", "reference"], name="storage_tariff_ref"),
            m.CheckConstraint(
                condition=m.Q(end__gte=m.F("start"), minimum__gte=0), name="storage_pricing_valid"
            ),
        ]


class StorageRate(Record):
    tariff = m.ForeignKey(StorageTariff, on_delete=P, related_name="items")
    product = m.ForeignKey(Product, on_delete=P, null=True, related_name="warehouse_rates")
    code = m.CharField(max_length=40)
    service = m.CharField(max_length=20)
    basis = m.CharField(max_length=16)
    free_days = m.PositiveIntegerField()
    allowance = units()
    step = m.DecimalField(max_digits=18, decimal_places=6)
    rate = m.DecimalField(max_digits=18, decimal_places=6)
    threshold = m.PositiveIntegerField(null=True)
    excess = m.DecimalField(max_digits=18, decimal_places=6, null=True)
    floor = m.DecimalField(max_digits=17, decimal_places=3)

    class Meta:
        constraints = [m.UniqueConstraint(fields=["tariff", "code"], name="storage_rate_code")]


class StorageBill(Reviewed):
    tariff = m.ForeignKey(StorageTariff, on_delete=P, related_name="bills")
    previous = m.ForeignKey("self", on_delete=P, null=True, related_name="adjustments")
    start = m.DateField()
    end = m.DateField()
    currency = m.CharField(max_length=3)
    total = m.DecimalField(max_digits=17, decimal_places=3)
    amount = m.DecimalField(max_digits=17, decimal_places=3)
    facts = m.JSONField()
    snapshot = m.CharField(max_length=64)
    invoice = m.CharField(max_length=100, blank=True)
    due = m.DateField(null=True)
    charge = m.OneToOneField("ops.Charge", on_delete=P, null=True, related_name="storage_bill")
    issued_by = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    issued = m.DateTimeField(null=True)
    posting = m.CharField(max_length=300, blank=True)
    current = m.BooleanField(default=False)
    recheck = m.BooleanField(default=False)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "invoice"],
                condition=~m.Q(invoice=""),
                name="storage_invoice_ref",
            ),
            m.UniqueConstraint(
                fields=["tariff", "start", "end"],
                condition=m.Q(current=True),
                name="active_rent_bill",
            ),
            m.CheckConstraint(
                condition=m.Q(start__lte=m.F("end"), total__gte=0), name="storage_period"
            ),
        ]
        indexes = [m.Index(fields=["tariff", "end", "current"])]


class StorageDispute(Reviewed):
    bill = m.ForeignKey(StorageBill, on_delete=P, related_name="disputes")
    reference = m.CharField(max_length=100)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "reference"], name="storage_dispute_ref"),
        ]


class HandlingChannel(Numbered):
    warehouse = m.ForeignKey(Warehouse, on_delete=P, related_name="channels")
    code = m.CharField(max_length=36)
    kind = m.CharField(max_length=16)
    name = m.CharField(max_length=100)
    minutes = m.PositiveIntegerField()
    weight = units()
    state = m.CharField(max_length=12, default="active")
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "code"], name="handling_channel"),
        ]


class HandlingJob(Numbered):
    contract = m.ForeignKey(StorageContract, on_delete=P, related_name="handling_jobs")
    channel = m.ForeignKey(HandlingChannel, on_delete=P, related_name="jobs")
    worker = m.ForeignKey(Membership, on_delete=P, related_name="+")
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    source = m.ForeignKey(Bin, on_delete=P, related_name="handling_out")
    target = m.ForeignKey(Bin, on_delete=P, related_name="handling_in")
    plate = m.CharField(max_length=80, blank=True)
    quantity = m.DecimalField(max_digits=20, decimal_places=3)
    state = m.CharField(max_length=12, default="queued")
    active = m.BooleanField(default=True)
    priority = m.PositiveSmallIntegerField()
    due = m.DateTimeField()
    attempt = m.PositiveIntegerField(default=1)
    last_at = m.DateTimeField(null=True)
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)
    event = m.OneToOneField(StockEvent, on_delete=P, null=True, related_name="handling")
    verification = m.JSONField(default=dict)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "plate"],
                condition=m.Q(active=True) & ~m.Q(plate=""),
                name="handling_tag",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "worker", "active", "priority", "due"])]


class HandlingLine(Record):
    job = m.ForeignKey(HandlingJob, on_delete=P, related_name="items")
    position = m.ForeignKey(StockPosition, on_delete=P, related_name="handling_lines")
    quantity = units()
    result = m.ForeignKey(StockPosition, on_delete=P, null=True, related_name="+")

    class Meta:
        constraints = [m.UniqueConstraint(fields=["job", "position"], name="handling_stock")]


class HandlingAttempt(Record):
    job = m.ForeignKey(HandlingJob, on_delete=P, related_name="attempts")
    seq = m.PositiveIntegerField()
    key = m.UUIDField(unique=True)
    digest = m.CharField(max_length=64)
    packet = m.JSONField()
    sent = m.DateTimeField()
    expires = m.DateTimeField()
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)

    class Meta:
        constraints = [m.UniqueConstraint(fields=["job", "seq"], name="handling_version")]


class HandlingReport(Record):
    attempt = m.ForeignKey(HandlingAttempt, on_delete=P, related_name="reports")
    reference = m.CharField(max_length=100)
    status = m.CharField(max_length=20)
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    at = m.DateTimeField()
    content = m.JSONField()
    evidence = m.CharField(max_length=300)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["workspace", "reference"], name="handling_receipt")
        ]


class HandlingReview(Record):
    job = m.ForeignKey(HandlingJob, on_delete=P, related_name="reviews")
    seq = m.PositiveIntegerField()
    outcome = m.CharField(max_length=20)
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)
    note = m.CharField(max_length=300, blank=True)

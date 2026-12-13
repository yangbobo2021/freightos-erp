# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m
from django.db.models.functions import Lower

from ..controls.models import Reviewed
from ..models import Customer, Membership, Numbered, Record
from ..supply.models import units

P = m.PROTECT


class FleetProfile(Numbered):
    code = m.CharField(max_length=36)
    state = m.CharField(max_length=12, default="active")
    reason = m.CharField(max_length=300, blank=True)
    evidence = m.CharField(max_length=300)

    class Meta(Numbered.Meta):
        abstract = True
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "code"], name="%(class)s_code"),
        ]


class Fleet(FleetProfile):
    name = m.CharField(max_length=160)
    kind = m.CharField(max_length=12)
    partner = m.ForeignKey(Customer, on_delete=P, null=True, related_name="fleets")
    home = m.CharField(max_length=5)
    zone = m.CharField(max_length=64)
    desk = m.CharField(max_length=120, blank=True)
    insurance = m.BooleanField(default=True)


class RoadDriver(FleetProfile):
    fleet = m.ForeignKey(Fleet, on_delete=P, related_name="drivers")
    name = m.CharField(max_length=100)
    issuer = m.CharField(max_length=2)
    identity = m.CharField(max_length=64)
    base = m.CharField(max_length=5)
    account = m.OneToOneField(Membership, on_delete=P, null=True, related_name="driving")
    contact = m.CharField(max_length=100, blank=True)

    class Meta(FleetProfile.Meta):
        constraints = [
            *FleetProfile.Meta.constraints,
            m.UniqueConstraint(Lower("identity"), "workspace", "issuer", name="driver_issuer"),
        ]


class RoadAsset(FleetProfile):
    fleet = m.ForeignKey(Fleet, on_delete=P, related_name="assets")
    registration = m.CharField(max_length=60)
    issuer = m.CharField(max_length=2)
    base = m.CharField(max_length=5)
    kind = m.CharField(max_length=16)
    configuration = m.CharField(max_length=24)
    coupling = m.CharField(max_length=24, blank=True)
    capacity = units()
    volume = units()
    pallets = m.PositiveIntegerField()
    length = units()
    width = units()
    height = units()
    tare = units()
    overall = units()
    low = m.DecimalField(max_digits=6, decimal_places=2, null=True)
    high = m.DecimalField(max_digits=6, decimal_places=2, null=True)
    sizes = m.JSONField(default=list)
    km = units()
    last_at = m.DateTimeField()
    inspect_by = m.DateField()
    service_km = units(null=True)

    class Meta(FleetProfile.Meta):
        constraints = [
            *FleetProfile.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "issuer", "registration"], name="road_plate"),
        ]


class FleetLicence(Reviewed):
    fleet = m.ForeignKey(Fleet, on_delete=P, related_name="licences")
    driver = m.ForeignKey(RoadDriver, on_delete=P, related_name="licences", null=True)
    asset = m.ForeignKey(RoadAsset, on_delete=P, related_name="licences", null=True)
    kind = m.CharField(max_length=12)
    reference = m.CharField(max_length=90)
    issuer = m.CharField(max_length=140)
    start = m.DateField()
    end = m.DateField()
    countries = m.JSONField()
    categories = m.JSONField()
    types = m.JSONField()
    withdrawn_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["fleet", "kind", "reference", "start"], name="fleet_licence_reference"
            ),
            m.CheckConstraint(
                condition=m.Q(driver=None) | m.Q(asset=None), name="single_credential_owner"
            ),
        ]
        indexes = [m.Index(fields=("fleet", "state", "end"))]


class RoadReading(Record):
    asset = m.ForeignKey(RoadAsset, on_delete=P, related_name="readings")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    at = m.DateTimeField()
    km = units()
    distance = units()
    source = m.CharField(max_length=36)
    reference = m.CharField(max_length=60, blank=True)
    energy = units(default=0)
    fuel = m.CharField(max_length=16, blank=True)
    evidence = m.CharField(max_length=300)

    class Meta:
        indexes = [m.Index(fields=["asset", "at"])]


class FleetService(Numbered):
    asset = m.ForeignKey(RoadAsset, on_delete=P, related_name="services")
    kind = m.CharField(max_length=12)
    state = m.CharField(max_length=12)
    start = m.DateTimeField()
    end = m.DateTimeField(null=True)
    began = m.DateTimeField(null=True)
    returned = m.DateTimeField(null=True)
    topic = m.CharField(max_length=240)
    responsible = m.CharField(max_length=140)
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)
    attempts = m.PositiveIntegerField(default=0)
    last_at = m.DateTimeField()

    class Meta(Numbered.Meta):
        indexes = [m.Index(fields=["asset", "state", "start"])]


class ServiceFinding(Record):
    service = m.ForeignKey(FleetService, on_delete=P, related_name="findings")
    kind = m.CharField(max_length=12)
    at = m.DateTimeField()
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)
    details = m.CharField(max_length=300, blank=True)
    km = units(null=True)
    inspect_by = m.DateField(null=True)
    service_km = units(null=True)


class ShiftRule(Reviewed):
    fleet = m.ForeignKey(Fleet, on_delete=P, related_name="shift_rules")
    reference = m.CharField(max_length=80)
    start = m.DateField()
    end = m.DateField()
    countries = m.JSONField()
    span = m.PositiveIntegerField()
    drive = m.PositiveIntegerField()
    continuous = m.PositiveIntegerField()
    pause = m.PositiveIntegerField()
    rest = m.PositiveIntegerField()
    days = m.PositiveIntegerField()
    window_span = m.PositiveIntegerField()
    window_drive = m.PositiveIntegerField()
    checks = m.JSONField()

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(fields=["fleet", "reference"], name="fleet_shift_policy"),
        ]


class OutsideDuty(Numbered):
    driver = m.ForeignKey(RoadDriver, on_delete=P, related_name="outside")
    start = m.DateTimeField()
    end = m.DateTimeField()
    drive = m.PositiveIntegerField()
    evidence = m.CharField(max_length=300)
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    state = m.CharField(max_length=12, default="active")
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["driver", "start"], condition=m.Q(state="active"), name="outside_duty_time"
            ),
        ]


class RoadShift(Numbered):
    fleet = m.ForeignKey(Fleet, on_delete=P, related_name="duties")
    assigned = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    relief = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    rule = m.ForeignKey(ShiftRule, on_delete=P, related_name="duties")
    driver = m.ForeignKey(RoadDriver, on_delete=P, related_name="duties")
    partner = m.ForeignKey(RoadDriver, on_delete=P, null=True, related_name="assist")
    power = m.ForeignKey(RoadAsset, on_delete=P, related_name="duties")
    trailer = m.ForeignKey(RoadAsset, on_delete=P, null=True, related_name="tow")
    start = m.DateTimeField()
    end = m.DateTimeField()
    countries = m.JSONField()
    categories = m.JSONField()
    km = units()
    drive = m.PositiveIntegerField()
    state = m.CharField(max_length=16, default="pending")
    snapshot = m.JSONField(default=dict)
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)
    began = m.DateTimeField(null=True)
    ended = m.DateTimeField(null=True)
    opening = units(null=True)
    closing = units(null=True)
    last_at = m.DateTimeField(null=True)
    activity = m.CharField(max_length=12, blank=True)
    person = m.CharField(max_length=12, blank=True)
    driven = m.PositiveIntegerField(default=0)
    shared = m.PositiveIntegerField(default=0)
    flagged = m.BooleanField(default=False)
    review = m.CharField(max_length=300, blank=True)
    reviewer = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)

    class Meta(Numbered.Meta):
        indexes = [
            m.Index(fields=[f, "start", "end"]) for f in ("power", "trailer", "driver", "partner")
        ]

    @property
    def load_unit(self):
        return self.trailer or self.power

    @property
    def crew(self):
        return [x for x in (self.driver, self.partner) if x]

    @property
    def units(self):
        return [x for x in (self.power, self.trailer) if x]


class DutyEvent(Record):
    shift = m.ForeignKey(RoadShift, on_delete=P, related_name="events")
    kind = m.CharField(max_length=16)
    at = m.DateTimeField()
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    person = m.CharField(max_length=12, blank=True)
    evidence = m.CharField(max_length=300)
    details = m.JSONField(default=dict)

    class Meta:
        indexes = [m.Index(fields=["shift", "at"])]


class RoadPlace(Numbered):
    code = m.CharField(max_length=40)
    name = m.CharField(max_length=160)
    kind = m.CharField(max_length=20)
    place = m.CharField(max_length=5)
    address = m.CharField(max_length=400)
    zone = m.CharField(max_length=64)
    warehouse = m.ForeignKey("ops.Warehouse", on_delete=P, null=True, related_name="destinations")
    contact = m.CharField(max_length=150, blank=True)
    instructions = m.CharField(max_length=400, blank=True)
    lat = m.DecimalField(max_digits=8, decimal_places=6)
    lon = m.DecimalField(max_digits=9, decimal_places=6)
    radius = m.PositiveIntegerField()
    clearance = units(null=True)
    gross = units(null=True)
    classes = m.JSONField()
    appointment = m.BooleanField(default=False)
    hours = m.JSONField(default=list)
    state = m.CharField(max_length=12, default="active")
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "code"], name="road_place_code"),
        ]


class RoadClosure(Record):
    place = m.ForeignKey(RoadPlace, on_delete=P, related_name="closures")
    start = m.DateField()
    end = m.DateField()
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)


class RoadOrder(Numbered):
    customer = m.ForeignKey(Customer, on_delete=P, related_name="cartage")
    reference = m.CharField(max_length=120)
    kind = m.CharField(max_length=16)
    purpose = m.CharField(max_length=16)
    shipment = m.ForeignKey("ops.Shipment", on_delete=P, null=True, related_name="cartage")
    container = m.ForeignKey("ops.Container", on_delete=P, null=True, related_name="cartage")
    outbound = m.ForeignKey("ops.Fulfilment", on_delete=P, null=True, related_name="cartage")
    chassis = m.ForeignKey(RoadAsset, on_delete=P, null=True, related_name="chassis_orders")
    previous = m.ForeignKey("self", on_delete=P, null=True, related_name="onward")
    loading = m.ForeignKey(RoadPlace, on_delete=P, related_name="pickups")
    unloading = m.ForeignKey(RoadPlace, on_delete=P, related_name="drops")
    ready = m.DateTimeField()
    collect_by = m.DateTimeField()
    due_from = m.DateTimeField()
    due = m.DateTimeField()
    load_time = m.PositiveIntegerField()
    unload_time = m.PositiveIntegerField()
    pickup_ref = m.CharField(max_length=90, blank=True)
    delivery_ref = m.CharField(max_length=90, blank=True)
    priority = m.PositiveSmallIntegerField()
    exclusive = m.BooleanField(default=False)
    goods = m.CharField(max_length=200)
    category = m.CharField(max_length=16)
    packages = m.PositiveIntegerField()
    weight = units()
    volume = units()
    pallets = m.PositiveIntegerField()
    length = units(null=True)
    width = units(null=True)
    height = units(null=True)
    low = m.DecimalField(max_digits=6, decimal_places=2, null=True)
    high = m.DecimalField(max_digits=6, decimal_places=2, null=True)
    equipment = m.CharField(max_length=20, blank=True)
    tare = units(default=0)
    configuration = m.CharField(max_length=24, blank=True)
    clearances = m.CharField(max_length=300, blank=True)
    instructions = m.CharField(max_length=500, blank=True)
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    state = m.CharField(max_length=16, default="open")
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)
    collected = m.DateTimeField(null=True)
    completed = m.DateTimeField(null=True)
    accepted = m.PositiveIntegerField(default=0)
    returned = m.PositiveIntegerField(default=0)
    shortage = m.PositiveIntegerField(default=0)
    disposition = m.CharField(max_length=20, blank=True)
    source = m.JSONField(default=dict)
    mail = m.ForeignKey("ops.Enquiry", on_delete=P, null=True, related_name="cartage")
    batch = m.ForeignKey("ops.RoadBatch", on_delete=P, null=True, related_name="orders")
    fingerprint = m.CharField(max_length=64, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                "customer",
                Lower("reference"),
                condition=~m.Q(state="void"),
                name="cartage_reference",
            ),
            m.UniqueConstraint(
                fields=["workspace", "fingerprint"],
                condition=~m.Q(state="void") & ~m.Q(fingerprint=""),
                name="road_origin_digest",
            ),
            m.UniqueConstraint(
                fields=["mail"], condition=~m.Q(state="void"), name="road_unique_mail"
            ),
            m.UniqueConstraint(
                fields=["outbound"], condition=~m.Q(state="void"), name="cartage_outbound"
            ),
            m.UniqueConstraint(
                fields=["previous"], condition=~m.Q(state="void"), name="cartage_next"
            ),
        ]
        indexes = [
            m.Index(fields=["workspace", "state", "ready"]),
            m.Index(fields=["shipment", "purpose"]),
        ]

    @property
    def gross(self):
        return self.weight + self.tare


class CartageChange(Record):
    order = m.ForeignKey(RoadOrder, on_delete=P, related_name="revisions")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    change = m.CharField(max_length=20)
    before = m.JSONField()
    evidence = m.CharField(max_length=300)


class RoadAlias(Numbered):
    customer = m.ForeignKey(Customer, on_delete=P, related_name="+")
    order = m.ForeignKey(RoadOrder, on_delete=P, related_name="aliases")
    direction = m.CharField(max_length=12)
    alias = m.CharField(max_length=200)
    normalized = m.CharField(max_length=200)
    place = m.ForeignKey(RoadPlace, on_delete=P, related_name="aliases")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)
    state = m.CharField(max_length=12, default="active")
    reason = m.CharField(max_length=300, blank=True)
    withdrawn_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["customer", "direction", "normalized"],
                condition=m.Q(state="active"),
                name="active_place_match",
            ),
        ]


class RoadBatch(Numbered):
    customer = m.ForeignKey(Customer, on_delete=P, related_name="road_imports")
    reference = m.CharField(max_length=120)
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    digest = m.CharField(max_length=64)
    evidence = m.CharField(max_length=300)
    columns = m.JSONField()
    count = m.PositiveIntegerField()
    state = m.CharField(max_length=12, default="created")
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["customer", "digest"],
                condition=m.Q(state="created"),
                name="active_road_import",
            ),
            m.UniqueConstraint(
                fields=["customer", "reference"],
                condition=m.Q(state="created"),
                name="active_import_ref",
            ),
        ]


class RoadMatrix(Reviewed):
    reference = m.CharField(max_length=120)
    provider = m.CharField(max_length=180)
    start = m.DateTimeField()
    end = m.DateTimeField()
    classes = m.JSONField()
    categories = m.JSONField()
    currency = m.CharField(max_length=3)
    count = m.PositiveIntegerField()
    digest = m.CharField(max_length=64)
    source = m.CharField(max_length=64, blank=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "reference"], name="road_matrix_ref"),
        ]


class RoadLink(Record):
    matrix = m.ForeignKey(RoadMatrix, on_delete=P, related_name="arcs")
    origin = m.ForeignKey(RoadPlace, on_delete=P, related_name="+")
    destination = m.ForeignKey(RoadPlace, on_delete=P, related_name="+")
    km = units()
    drive = m.PositiveIntegerField()
    gross = units()
    clearance = units()
    toll = units()
    countries = m.JSONField()
    row = m.PositiveIntegerField()

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["matrix", "origin", "destination"], name="road_link_route")
        ]


class RoadPlan(Numbered):
    matrix = m.ForeignKey(RoadMatrix, on_delete=P, related_name="plans")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    focus = m.CharField(max_length=20)
    state = m.CharField(max_length=16, default="reserved")
    query = m.JSONField()
    summary = m.JSONField()
    snapshot = m.CharField(max_length=64)
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)


class RoadRun(Numbered):
    plan = m.ForeignKey(RoadPlan, on_delete=P, related_name="runs")
    shift = m.ForeignKey(RoadShift, on_delete=P, related_name="runs")
    origin = m.ForeignKey(RoadPlace, on_delete=P, related_name="+")
    destination = m.ForeignKey(RoadPlace, on_delete=P, related_name="+")
    start = m.DateTimeField()
    end = m.DateTimeField()
    km = units()
    empty = units()
    drive = m.PositiveIntegerField()
    pause = m.PositiveIntegerField()
    waiting = m.PositiveIntegerField()
    slack = m.PositiveIntegerField()
    peak = units()
    cost = m.DecimalField(max_digits=20, decimal_places=3)
    currency = m.CharField(max_length=3)
    state = m.CharField(max_length=16, default="planned")
    snapshot = m.JSONField()
    reason = m.CharField(max_length=300, blank=True)
    began = m.DateTimeField(null=True)
    ended = m.DateTimeField(null=True)
    last_at = m.DateTimeField(null=True)
    current = m.PositiveIntegerField(default=1)
    opening = units(null=True)
    closing = units(null=True)
    latest = m.JSONField(default=dict)
    revised_matrix = m.ForeignKey(RoadMatrix, null=True, on_delete=P, related_name="revisions")

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["shift"],
                condition=~m.Q(state__in=["void", "declined", "complete", "closed"]),
                name="road_run_active",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "start"])]


class RoadStop(Record):
    run = m.ForeignKey(RoadRun, on_delete=P, related_name="stops")
    sequence = m.PositiveIntegerField()
    place = m.ForeignKey(RoadPlace, on_delete=P, related_name="visits")
    kind = m.CharField(max_length=16)
    order = m.ForeignKey(RoadOrder, on_delete=P, null=True, related_name="stops")
    road = m.ForeignKey(RoadLink, on_delete=P, null=True, related_name="visits")
    km = units()
    drive = m.PositiveIntegerField()
    pause = m.PositiveIntegerField()
    arrival = m.DateTimeField()
    work = m.DateTimeField()
    end = m.DateTimeField()
    weight = units()
    volume = units()
    pallets = m.PositiveIntegerField()
    state = m.CharField(max_length=16, default="planned")
    arrived = m.DateTimeField(null=True)
    started = m.DateTimeField(null=True)
    departed = m.DateTimeField(null=True)
    packages = m.PositiveIntegerField(default=0)
    meter = units(null=True)
    handled = m.DateTimeField(null=True)
    required = m.PositiveIntegerField(null=True)
    earliest = m.DateTimeField(null=True)
    deadline = m.DateTimeField(null=True)
    duration = m.PositiveIntegerField(null=True)
    appointment = m.CharField(max_length=90, blank=True)

    details = m.JSONField(default=dict)

    @property
    def expected(self):
        if self.required is not None:
            return self.required
        return self.order.packages if self.order_id else 0

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["run", "sequence"], name="road_stop_ordering"),
            m.UniqueConstraint(
                fields=["order", "kind"],
                condition=m.Q(order__isnull=False, kind__in=["pickup", "drop"])
                & ~m.Q(state__in=["void", "diverted"]),
                name="road_stop_assignment",
            ),
        ]
        indexes = [m.Index(fields=["place", "kind", "departed"])]


class RoadEvent(Numbered):
    run = m.ForeignKey(RoadRun, on_delete=P, related_name="events")
    stop = m.ForeignKey(RoadStop, on_delete=P, related_name="events", null=True)
    kind = m.CharField(max_length=20)
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    at = m.DateTimeField()
    reference = m.CharField(max_length=120, blank=True)
    witness = m.CharField(max_length=120, blank=True)
    pieces = m.PositiveIntegerField(default=0)
    evidence = m.CharField(max_length=300)
    details = m.JSONField(default=dict)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                "stop", Lower("reference"), condition=m.Q(kind="batch"), name="road_stop_receipt"
            ),
        ]
        indexes = [m.Index(fields=["run", "at"])]


class RoadReceipt(Reviewed):
    event = m.ForeignKey(RoadEvent, on_delete=P, related_name="receipts")
    previous = m.ForeignKey("self", null=True, on_delete=P, related_name="edits")
    reference = m.CharField(max_length=120)
    witness = m.CharField(max_length=120)
    authorised = m.BooleanField(default=False)
    signature = m.BinaryField(null=True)
    photo = m.BinaryField(null=True)
    mime = m.CharField(max_length=24, blank=True)
    signed_hash = m.CharField(max_length=64, blank=True)
    photo_hash = m.CharField(max_length=64, blank=True)
    review_needed = m.BooleanField(default=False)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["event"], condition=m.Q(state="active"), name="road_event_receipt"
            ),
            m.UniqueConstraint(
                fields=["event"], condition=m.Q(state="draft"), name="road_receipt_edit"
            ),
        ]
        indexes = [
            m.Index(fields=["workspace", "signed_hash"]),
            m.Index(fields=["workspace", "photo_hash"]),
        ]


class RoadIssue(Numbered):
    run = m.ForeignKey(RoadRun, on_delete=P, related_name="issues")
    stop = m.ForeignKey(RoadStop, on_delete=P, related_name="issues")
    kind = m.CharField(max_length=24)
    reporter = m.ForeignKey(Membership, on_delete=P, related_name="+")
    at = m.DateTimeField()
    evidence = m.CharField(max_length=300)
    state = m.CharField(max_length=12, default="open")
    before = m.JSONField()
    pending = m.PositiveIntegerField()
    decision = m.CharField(max_length=20, blank=True)
    reviewer = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    decided = m.DateTimeField(null=True)
    resolution = m.CharField(max_length=300, blank=True)
    results = m.JSONField(default=dict)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["run"], condition=m.Q(state="open"), name="road_incident_open"
            ),
        ]


class RoadDispatchNote(Record):
    run = m.ForeignKey(RoadRun, on_delete=P, related_name="messages")
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    from_crew = m.BooleanField()
    body = m.CharField(max_length=600)
    priority = m.BooleanField()
    receipt = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    seen = m.DateTimeField(null=True)

    class Meta:
        indexes = [
            m.Index(fields=["workspace", "from_crew", "seen", "run"]),
            m.Index(fields=["run", "id"]),
        ]


class RoadSignal(Record):
    """Last indication per stop. Device coordinates are transient inputs only."""

    stop = m.OneToOneField(RoadStop, on_delete=P, related_name="indication")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    at = m.DateTimeField()
    mode = m.CharField(max_length=12)
    meters = m.PositiveIntegerField()
    radius = m.PositiveIntegerField()
    accuracy = m.PositiveIntegerField()
    fence = m.CharField(max_length=12)
    entered = m.DateTimeField(null=True)
    eta = m.DateTimeField(null=True)
    status = m.CharField(max_length=24)
    basis = m.JSONField()


class RoadTariff(Reviewed):
    reference = m.CharField(max_length=120)
    side = m.CharField(max_length=16)
    party = m.ForeignKey(Customer, on_delete=P, related_name="haul_tariffs")
    fleet = m.ForeignKey(Fleet, on_delete=P, null=True, related_name="tariffs")
    driver = m.ForeignKey(RoadDriver, on_delete=P, null=True, related_name="tariffs")
    loading = m.ForeignKey(RoadPlace, on_delete=P, null=True, related_name="+")
    unloading = m.ForeignKey(RoadPlace, on_delete=P, null=True, related_name="+")
    vehicle = m.CharField(max_length=20, blank=True)
    kind = m.CharField(max_length=16, blank=True)
    category = m.CharField(max_length=16, blank=True)
    currency = m.CharField(max_length=3)
    priority = m.PositiveSmallIntegerField()
    start = m.DateField()
    end = m.DateField()
    minimum = m.DecimalField(max_digits=17, decimal_places=3)
    documents = m.CharField(max_length=16)
    terms = m.JSONField()
    scope = m.CharField(max_length=64)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "reference"], name="road_tariff_ref"),
        ]
        indexes = [m.Index(fields=["workspace", "state", "party", "start", "end"])]


class RoadBill(Reviewed):
    run = m.ForeignKey(RoadRun, on_delete=P, related_name="bills")
    order = m.ForeignKey(RoadOrder, on_delete=P, related_name="bills", null=True)
    tariff = m.ForeignKey(RoadTariff, on_delete=P, related_name="bills")
    selection = m.CharField(max_length=16)
    scope = m.CharField(max_length=64)
    currency = m.CharField(max_length=3)
    direction = m.CharField(max_length=2)
    amount = m.DecimalField(max_digits=17, decimal_places=3)
    snapshot = m.CharField(max_length=64)
    facts = m.JSONField()
    review_note = m.CharField(max_length=300, blank=True)
    invoice = m.CharField(max_length=100, blank=True)
    due = m.DateField(null=True)
    issued = m.DateTimeField(null=True)
    issued_by = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    posting = m.CharField(max_length=300, blank=True)
    recheck = m.BooleanField(default=False)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["run", "scope"],
                condition=~m.Q(state__in=["rejected", "void"]),
                name="one_active_road_settlement",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "tariff", "state", "issued"])]


class RoadVoucher(Record):
    bill = m.ForeignKey(RoadBill, on_delete=P, related_name="vouchers")
    issuer = m.CharField(max_length=100)
    reference = m.CharField(max_length=100)
    direction = m.CharField(max_length=2)
    active = m.BooleanField(default=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["workspace", "direction", "issuer", "reference"],
                condition=m.Q(active=True),
                name="once_per_voucher_side",
            )
        ]


class RoadPosting(Record):
    bill = m.ForeignKey(RoadBill, on_delete=P, related_name="postings")
    order = m.ForeignKey(RoadOrder, on_delete=P, related_name="postings")
    charge = m.OneToOneField("ops.Charge", on_delete=P, related_name="road_posting")

    class Meta:
        constraints = [m.UniqueConstraint(fields=["bill", "order"], name="one_road_share")]


class RoadDispute(Reviewed):
    bill = m.ForeignKey(RoadBill, on_delete=P, related_name="disputes")
    reference = m.CharField(max_length=100)


class RoadBillCheck(Record):
    bill = m.ForeignKey(RoadBill, on_delete=P, related_name="checks")
    reviewer = m.ForeignKey(Membership, on_delete=P, related_name="+")
    proofs = m.JSONField()
    evidence = m.CharField(max_length=300)


class RoadPayAdvice(Numbered):
    bill = m.ForeignKey(RoadBill, on_delete=P, related_name="advices")
    payee = m.ForeignKey(Membership, on_delete=P, related_name="+")
    publisher = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)
    acknowledged = m.DateTimeField(null=True)
    receipt = m.CharField(max_length=300, blank=True)
    withdrawn = m.DateTimeField(null=True)
    withdrawn_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["bill"],
                condition=m.Q(withdrawn__isnull=True),
                name="one_current_road_advice",
            ),
        ]


class EnergyStatement(Reviewed):
    fleet = m.ForeignKey(Fleet, on_delete=P, related_name="energy_bills")
    vendor = m.ForeignKey(Customer, on_delete=P, related_name="energy_bills")
    invoice = m.CharField(max_length=100)
    currency = m.CharField(max_length=3)
    start = m.DateField()
    end = m.DateField()
    amount = m.DecimalField(max_digits=17, decimal_places=3)
    snapshot = m.CharField(max_length=64)
    facts = m.JSONField()
    deviation = m.CharField(max_length=300, blank=True)
    posting = m.CharField(max_length=300, blank=True)
    issued_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    charge = m.OneToOneField("ops.Charge", on_delete=P, related_name="energy_statement", null=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["vendor", "invoice"],
                condition=~m.Q(state__in=["rejected", "void"]),
                name="one_energy_invoice",
            ),
        ]
        indexes = [m.Index(fields=["fleet", "state", "end"])]


class EnergyMatch(Record):
    statement = m.ForeignKey(EnergyStatement, on_delete=P, related_name="matches")
    reading = m.ForeignKey(RoadReading, on_delete=P, related_name="matches")
    active = m.BooleanField(default=True)
    currency = m.CharField(max_length=3)
    amount = m.DecimalField(max_digits=17, decimal_places=3)
    quantity = m.DecimalField(max_digits=14, decimal_places=3)
    distance = units()
    at = m.DateTimeField()

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["reading"], condition=m.Q(active=True), name="energy_read_once"
            )
        ]


class EnergyTicket(Record):
    match = m.ForeignKey(EnergyMatch, on_delete=P, related_name="tickets")
    vendor = m.ForeignKey(Customer, on_delete=P, related_name="energy_tickets")
    reference = m.CharField(max_length=100)
    active = m.BooleanField(default=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["vendor", "reference"],
                condition=m.Q(active=True),
                name="energy_voucher_once",
            )
        ]


class EnergyClaim(Reviewed):
    bill = m.ForeignKey(EnergyStatement, on_delete=P, related_name="claims")
    reference = m.CharField(max_length=100)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(fields=["bill", "reference"], name="unique_energy_claim"),
        ]

# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..models import Customer, Leg, Membership, Numbered, Record, Shipment


class Station(Numbered):
    code = m.CharField(max_length=24)
    place = m.CharField(max_length=5)
    name = m.CharField(max_length=120)
    agent = m.ForeignKey(Customer, on_delete=m.PROTECT, related_name="stations")
    transfer = m.PositiveIntegerField()
    controlled = m.JSONField(default=list)
    authority = m.CharField(max_length=300, blank=True)
    state = m.CharField(max_length=16, default="open")
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "code"], name="station_unique"),
        ]


class ServiceRun(Numbered):
    start = m.ForeignKey(Station, on_delete=m.PROTECT, related_name="outbound")
    end = m.ForeignKey(Station, on_delete=m.PROTECT, related_name="inbound")
    mode = m.CharField(max_length=12)
    carrier = m.CharField(max_length=100)
    service = m.CharField(max_length=120)
    depart = m.DateTimeField()
    arrive = m.DateTimeField()
    capacity = m.PositiveIntegerField()
    weight = m.DecimalField(max_digits=14, decimal_places=3)
    volume = m.DecimalField(max_digits=14, decimal_places=3)
    state = m.CharField(max_length=16, default="open")
    sent_at = m.DateTimeField(null=True)
    sent_by = m.ForeignKey(Membership, on_delete=m.PROTECT, null=True, related_name="+")
    evidence = m.CharField(max_length=300, blank=True)
    received_at = m.DateTimeField(null=True)
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "start", "end", "service", "carrier", "depart"],
                name="service_unique",
            ),
        ]
        indexes = [m.Index(fields=("workspace", "state", "depart"))]


class HubPlan(Numbered):
    shipment = m.ForeignKey(Shipment, on_delete=m.PROTECT, related_name="hub_plans")
    ready = m.DateTimeField()
    deadline = m.DateTimeField(null=True)
    policy = m.CharField(max_length=20)
    state = m.CharField(max_length=16, default="reserved")
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["shipment"], condition=~m.Q(state="void"), name="active_hub_plan"
            ),
        ]


class Passage(Record):
    plan = m.ForeignKey(HubPlan, on_delete=m.PROTECT, related_name="passages")
    run = m.ForeignKey(ServiceRun, on_delete=m.PROTECT, related_name="passages")
    leg = m.OneToOneField(Leg, on_delete=m.PROTECT, related_name="passage")
    state = m.CharField(max_length=16, default="reserved")
    forecast = m.PositiveIntegerField(default=0)
    sample = m.PositiveIntegerField(default=0)
    evidence = m.CharField(max_length=300, blank=True)
    reason = m.CharField(max_length=300, blank=True)
    released_at = m.DateTimeField(null=True)
    resolved_by = m.ForeignKey(Membership, on_delete=m.PROTECT, null=True, related_name="+")
    resolution = m.CharField(max_length=300, blank=True)
    forwarded = m.PositiveIntegerField(null=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["plan", "run"], condition=~m.Q(state="void"), name="one_plan_per_run"
            )
        ]


class HandOff(Record):
    passage = m.ForeignKey(Passage, on_delete=m.PROTECT, related_name="receipts")
    mark = m.CharField(max_length=60)
    packages = m.PositiveIntegerField()
    damaged = m.PositiveIntegerField()
    received_at = m.DateTimeField()
    actor = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+")
    evidence = m.CharField(max_length=300)
    note = m.CharField(max_length=300, blank=True)
    void_reason = m.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["passage", "mark"],
                condition=m.Q(void_reason=""),
                name="active_mark_in_passage",
            )
        ]


class HubAgreement(Numbered):
    label = m.CharField(max_length=100)
    client = m.ForeignKey(Customer, on_delete=m.PROTECT, related_name="hub_terms", null=True)
    origin = m.CharField(max_length=5)
    destination = m.CharField(max_length=5)
    direction = m.CharField(max_length=16)
    mode = m.CharField(max_length=12)
    category = m.CharField(max_length=16, blank=True)
    valid = m.DateField()
    expiry = m.DateField()
    currency = m.CharField(max_length=3)
    loss = m.CharField(max_length=16)
    state = m.CharField(max_length=12, default="review")
    author = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+")
    reviewer = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+", null=True)
    evidence = m.CharField(max_length=300)
    decision = m.CharField(max_length=300, blank=True)
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "label"], name="hub_contract_reference"),
        ]


class SharePartner(Record):
    terms = m.ForeignKey(HubAgreement, on_delete=m.PROTECT, related_name="partners")
    agent = m.ForeignKey(Customer, on_delete=m.PROTECT, related_name="hub_shares")
    points = m.PositiveIntegerField()

    class Meta:
        constraints = [m.UniqueConstraint(fields=["terms", "agent"], name="hub_partner_share")]


class HubRate(Record):
    terms = m.ForeignKey(HubAgreement, on_delete=m.PROTECT, related_name="rates")
    name = m.CharField(max_length=100)
    provider = m.ForeignKey(Customer, on_delete=m.PROTECT, related_name="hub_services", null=True)
    bearer = m.ForeignKey(Customer, on_delete=m.PROTECT, related_name="hub_burdens", null=True)
    account = m.CharField(max_length=12)
    basis = m.CharField(max_length=16)
    rate = m.DecimalField(max_digits=20, decimal_places=6)
    minimum = m.DecimalField(max_digits=17, decimal_places=3)


class HubClearing(Numbered):
    terms = m.ForeignKey(HubAgreement, on_delete=m.PROTECT, related_name="clearings")
    plan = m.ForeignKey(HubPlan, on_delete=m.PROTECT, related_name="clearings")
    income = m.ForeignKey("ops.Charge", on_delete=m.PROTECT, null=True, related_name="hub_sources")
    reference = m.CharField(max_length=100)
    due = m.DateField()
    billing = m.JSONField(default=dict)
    state = m.CharField(max_length=16, default="review")
    evidence = m.CharField(max_length=300)
    author = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+")
    reviewer = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+", null=True)
    decision = m.CharField(max_length=300, blank=True)
    snapshot = m.CharField(max_length=64)
    report = m.JSONField()
    void_reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["plan"],
                condition=m.Q(state__in=("review", "issued")),
                name="hub_active_clearing",
            ),
        ]


class ProfitChange(Numbered):
    clearing = m.ForeignKey(HubClearing, on_delete=m.PROTECT, related_name="changes")
    reference = m.CharField(max_length=100)
    due = m.DateField()
    billing = m.JSONField(default=dict)
    state = m.CharField(max_length=16, default="review")
    evidence = m.CharField(max_length=300)
    author = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+")
    reviewer = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+", null=True)
    decision = m.CharField(max_length=300, blank=True)
    report = m.JSONField()
    void_reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["clearing"], condition=m.Q(state="review"), name="one_pending_change"
            ),
        ]


class HubPosting(Record):
    bill = m.OneToOneField(
        "ops.FreightBill", on_delete=m.PROTECT, null=True, related_name="gateway_posting"
    )
    clearing = m.ForeignKey(HubClearing, on_delete=m.PROTECT, related_name="postings")
    change = m.ForeignKey(ProfitChange, on_delete=m.PROTECT, related_name="postings", null=True)
    party = m.ForeignKey(Customer, on_delete=m.PROTECT, related_name="hub_postings")
    charge = m.OneToOneField("ops.Charge", on_delete=m.PROTECT, related_name="hub_posting")

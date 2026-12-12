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

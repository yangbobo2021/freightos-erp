# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..controls.models import Reviewed
from ..models import Customer, Membership, Numbered
from ..supply.models import units

P = m.PROTECT


class RailStation(Reviewed):
    network = m.CharField(max_length=40)
    code = m.CharField(max_length=50)
    name = m.CharField(max_length=140)
    operator = m.ForeignKey(Customer, on_delete=P, related_name="rail_stations")
    place = m.CharField(max_length=5)
    zone = m.CharField(max_length=64)
    address = m.CharField(max_length=250)
    yard = m.CharField(max_length=120, blank=True)
    transfer = m.PositiveIntegerField()
    gauges = m.JSONField()
    services = m.JSONField()
    categories = m.JSONField()

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "network", "code"],
                condition=~m.Q(state__in=["rejected", "withdrawn"]),
                name="unique_station_by_network",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "place"])]


class RailWagon(Reviewed):
    scheme = m.CharField(max_length=12)
    authority = m.CharField(max_length=48)
    serial = m.CharField(max_length=60)
    identity = m.CharField(max_length=120)
    owner = m.ForeignKey(Customer, on_delete=P, related_name="rail_wagons")
    tenure = m.CharField(max_length=12)
    kind = m.CharField(max_length=16)
    model = m.CharField(max_length=60)
    gauge = m.PositiveIntegerField()
    tare = units()
    payload = units()
    volume = units()
    length = units()
    categories = m.JSONField()
    patterns = m.JSONField()
    shared = m.BooleanField(default=False)
    reference = m.CharField(max_length=100)
    start = m.DateField()
    end = m.DateField()
    inspection = m.DateField()
    station = m.ForeignKey(RailStation, on_delete=P, related_name="wagons", null=True)
    last_at = m.DateTimeField(null=True)
    holder = m.CharField(max_length=140, blank=True)
    held = m.BooleanField(default=False)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "identity"],
                condition=~m.Q(state__in=["rejected", "withdrawn"]),
                name="unique_wagon_identity",
            ),
            m.CheckConstraint(condition=m.Q(end__gte=m.F("start")), name="wagon_term_order"),
        ]
        indexes = [m.Index(fields=["workspace", "state", "station"])]


class WagonRenewal(Reviewed):
    wagon = m.ForeignKey(RailWagon, on_delete=P, related_name="renewals")
    reference = m.CharField(max_length=100)
    end = m.DateField()
    inspection = m.DateField()
    original = m.JSONField()

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["wagon"], condition=m.Q(state="draft"), name="one_pending_wagon_renewal"
            ),
        ]


class WagonEvent(Numbered):
    wagon = m.ForeignKey(RailWagon, on_delete=P, related_name="events")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    kind = m.CharField(max_length=16)
    at = m.DateTimeField()
    origin = m.ForeignKey(RailStation, on_delete=P, null=True, related_name="+")
    station = m.ForeignKey(RailStation, on_delete=P, null=True, related_name="wagon_events")
    reference = m.CharField(max_length=100)
    counterparty = m.CharField(max_length=140)
    evidence = m.CharField(max_length=300)
    details = m.JSONField(default=dict)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["wagon", "kind", "reference"], name="rail_wagon_event_once"),
        ]

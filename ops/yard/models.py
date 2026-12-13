# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..models import Customer, Membership, Numbered, Record
from ..road.models import RoadPlace
from ..supply.models import units

P = m.PROTECT


class Yard(Numbered):
    site = m.OneToOneField(RoadPlace, on_delete=P, related_name="yard")
    code = m.CharField(max_length=40)
    kind = m.CharField(max_length=16)
    operator = m.ForeignKey(Customer, null=True, on_delete=P, related_name="depots")
    services = m.JSONField()
    inbound = m.PositiveIntegerField()
    outbound = m.PositiveIntegerField()
    transfer = m.PositiveIntegerField()
    scale = m.PositiveIntegerField()
    early = m.PositiveIntegerField()
    late = m.PositiveIntegerField()
    state = m.CharField(max_length=16, default="active")
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "code"], name="yard_code"),
        ]


class YardGrant(Record):
    yard = m.ForeignKey(Yard, on_delete=P, related_name="grants")
    clerk = m.ForeignKey(Membership, on_delete=P, related_name="yards")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)
    ended = m.DateTimeField(null=True)
    ended_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    reason = m.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["yard", "clerk"], condition=m.Q(ended__isnull=True), name="yard_grant_open"
            )
        ]


class YardPoint(Numbered):
    yard = m.ForeignKey(Yard, on_delete=P, related_name="points")
    code = m.CharField(max_length=40)
    area = m.CharField(max_length=40)
    kind = m.CharField(max_length=16)
    direction = m.CharField(max_length=8)
    bay = m.PositiveIntegerField(null=True)
    row = m.PositiveIntegerField(null=True)
    tier = m.PositiveIntegerField(null=True)
    height = units(null=True)
    gross = units()
    classes = m.JSONField()
    equipment = m.JSONField()
    categories = m.JSONField()
    plugged = m.BooleanField(default=False)
    priority = m.PositiveIntegerField()
    state = m.CharField(max_length=16, default="active")
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        indexes = [m.Index(fields=["yard", "kind", "state"])]
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["yard", "code"], name="yard_point_code"),
            m.UniqueConstraint(
                fields=["yard", "area", "bay", "row", "tier"],
                condition=m.Q(kind="stack"),
                name="yard_coordinates",
            ),
        ]


class YardBlock(Record):
    point = m.ForeignKey(YardPoint, on_delete=P, related_name="blocks")
    start = m.DateTimeField()
    end = m.DateTimeField()
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300, blank=True)
    revoked = m.DateTimeField(null=True)
    revoked_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)

    class Meta:
        indexes = [m.Index(fields=["point", "start", "end"])]
        constraints = [
            m.CheckConstraint(condition=m.Q(start__lt=m.F("end")), name="yard_block_interval")
        ]

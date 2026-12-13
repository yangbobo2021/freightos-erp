# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..controls.models import Reviewed
from ..models import Customer, Record
from ..supply.models import units

P = m.PROTECT
CURRENT = ~m.Q(state__in=["rejected", "withdrawn"])


class RiverTerminal(Reviewed):
    network = m.CharField(max_length=40)
    code = m.CharField(max_length=50)
    name = m.CharField(max_length=140)
    operator = m.ForeignKey(Customer, on_delete=P, related_name="river_terminals")
    place = m.CharField(max_length=5)
    zone = m.CharField(max_length=64)
    address = m.CharField(max_length=250)
    ris = m.CharField(max_length=40, blank=True)
    services = m.JSONField()
    categories = m.JSONField()
    transfer = m.PositiveIntegerField()
    refresh = m.PositiveIntegerField()

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "network", "code"],
                condition=CURRENT,
                name="river_terminal_identity",
            ),
            m.UniqueConstraint(
                fields=["workspace", "ris"],
                condition=CURRENT & ~m.Q(ris=""),
                name="river_terminal_ris",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "place", "state"])]


class Capacity(Reviewed):
    payload = units()
    volume = units()
    teu = units()
    plugs = m.PositiveIntegerField()
    start = m.DateField()
    end = m.DateField()
    reference = m.CharField(max_length=100)

    class Meta(Reviewed.Meta):
        abstract = True


class RiverCraft(Capacity):
    scheme = m.CharField(max_length=12)
    authority = m.CharField(max_length=80)
    serial = m.CharField(max_length=50)
    identity = m.CharField(max_length=150)
    name = m.CharField(max_length=140)
    flag = m.CharField(max_length=2)
    owner = m.ForeignKey(Customer, on_delete=P, related_name="river_fleet")
    tenure = m.CharField(max_length=16)
    kind = m.CharField(max_length=16)
    categories = m.JSONField(default=list)
    services = m.JSONField(default=list)
    inspection = m.DateField()
    held = m.BooleanField(default=False)

    class Meta(Capacity.Meta):
        constraints = [
            *Capacity.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "identity"], condition=CURRENT, name="river_craft_identity"
            ),
            m.CheckConstraint(
                condition=m.Q(end__gte=m.F("start"), inspection__gte=m.F("start")),
                name="river_craft_term",
            ),
        ]


class RiverSet(Capacity):
    operator = m.ForeignKey(Customer, on_delete=P, related_name="river_sets")
    name = m.CharField(max_length=140)
    lead = m.ForeignKey(RiverCraft, on_delete=P, related_name="leads")

    class Meta(Capacity.Meta):
        constraints = [
            *Capacity.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "operator", "reference"],
                condition=CURRENT,
                name="river_contract_identity",
            ),
            m.CheckConstraint(condition=m.Q(end__gte=m.F("start")), name="river_set_term"),
        ]


class RiverMember(Record):
    formation = m.ForeignKey(RiverSet, on_delete=P, related_name="members")
    vessel = m.ForeignKey(RiverCraft, on_delete=P, related_name="memberships")
    position = m.PositiveIntegerField()

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["formation", "position"], name="river_member_order"),
            m.UniqueConstraint(fields=["formation", "vessel"], name="river_member_one"),
        ]

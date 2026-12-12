# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..controls.models import Reviewed
from ..entries.models import Entry
from ..models import CargoLine, Membership, Record
from ..supply.models import Product, units
from ..transit.models import money

P = m.PROTECT


class BondSite(Reviewed):
    reference = m.CharField(max_length=100)
    code = m.CharField(max_length=40)
    kind = m.CharField(max_length=12)
    country = m.CharField(max_length=2)
    holder = m.CharField(max_length=180)
    authority = m.CharField(max_length=160)
    address = m.CharField(max_length=300)
    terms = m.TextField(max_length=1000)
    currency = m.CharField(max_length=3)
    limit = money()
    valid_from = m.DateField()
    valid_until = m.DateField()

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "code"],
                condition=m.Q(state__in=["draft", "active"]),
                name="bond_active_site",
            ),
        ]


class BondLot(Reviewed):
    site = m.ForeignKey(BondSite, on_delete=P, related_name="lots")
    parent = m.ForeignKey("self", null=True, on_delete=P, related_name="children")
    cargo = m.ForeignKey(CargoLine, on_delete=P, related_name="bond_lots")
    product = m.ForeignKey(Product, on_delete=P, related_name="bond_lots")
    reference = m.CharField(max_length=120)
    line = m.PositiveIntegerField()
    procedure = m.CharField(max_length=60)
    status = m.CharField(max_length=60)
    declared = units()
    quantity = units()
    duty = money()
    admitted = m.DateTimeField()
    expiry = m.DateField()
    facts = m.JSONField()
    last_at = m.DateTimeField(null=True)
    stock = units(default=0)
    exposure = money(default=0)
    reserved = units(default=0)
    committed = money(default=0)
    away = units(default=0)
    hold = m.BooleanField(default=False)

    @property
    def available(self):
        return self.stock - self.reserved

    class Meta(Reviewed.Meta):
        indexes = [m.Index(fields=["workspace", "state", "expiry"])]
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["site", "reference", "line"],
                condition=~m.Q(state="rejected"),
                name="bond_admission_line",
            ),
            m.CheckConstraint(
                condition=m.Q(
                    away__gte=0,
                    reserved__gte=m.F("away"),
                    stock__gte=m.F("reserved"),
                    exposure__gte=m.F("committed"),
                    committed__gte=0,
                ),
                name="bond_balances",
            ),
        ]


class BondMove(Reviewed):
    lot = m.ForeignKey(BondLot, on_delete=P, related_name="moves")
    target = m.ForeignKey(BondSite, null=True, on_delete=P, related_name="pending")
    intake = m.OneToOneField(BondLot, null=True, on_delete=P, related_name="from_move")
    entry_revision = m.PositiveIntegerField(null=True)
    entry = m.ForeignKey(Entry, null=True, on_delete=P, related_name="bond_moves")
    kind = m.CharField(max_length=12)
    reference = m.CharField(max_length=120)
    line = m.PositiveIntegerField()
    procedure = m.CharField(max_length=60)
    quantity = units()
    duty = money()
    recipient = m.CharField(max_length=180)
    due = m.DateField(null=True)
    left_at = m.DateTimeField(null=True)
    finished_at = m.DateTimeField(null=True)
    outcome = m.CharField(max_length=300, blank=True)

    class Meta(Reviewed.Meta):
        indexes = [m.Index(fields=["workspace", "state", "due"])]
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "reference", "line"],
                condition=~m.Q(state__in=["void", "rejected"]),
                name="bond_move_line",
            ),
        ]


class BondPost(Record):
    lot = m.ForeignKey(BondLot, on_delete=P, related_name="posts")
    move = m.ForeignKey(BondMove, null=True, on_delete=P, related_name="posts")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    at = m.DateTimeField()
    kind = m.CharField(max_length=16)
    evidence = m.CharField(max_length=300)
    change = units()
    delta = money()
    stock = units()
    exposure = money()
    reserved = units()
    committed = money()
    away = units()
    counted = units(null=True)
    hold = m.BooleanField(default=False)

    class Meta:
        ordering = ["pk"]
        indexes = [m.Index(fields=["lot", "at"])]


class BondExtension(Reviewed):
    site = m.ForeignKey(BondSite, on_delete=P, related_name="extensions")
    lot = m.ForeignKey(BondLot, on_delete=P, related_name="extensions", null=True)
    previous = m.DateField()
    valid_until = m.DateField()
    reference = m.CharField(max_length=120)

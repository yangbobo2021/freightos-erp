# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..controls.models import Reviewed
from ..duty.models import DutyNotice
from ..models import CargoLine, Membership, Record, Shipment

P = m.PROTECT


class ExciseMove(Reviewed):
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="excise_moves")
    jurisdiction = m.CharField(max_length=2)
    kind = m.CharField(max_length=16)
    gate = m.CharField(max_length=12)
    holder = m.CharField(max_length=80)
    facility = m.CharField(max_length=100)
    receiver = m.CharField(max_length=180)
    destination = m.CharField(max_length=180)
    license = m.CharField(max_length=180)
    valid_from = m.DateField()
    valid_until = m.DateField()
    guarantee = m.CharField(max_length=220)
    currency = m.CharField(max_length=3)
    notice = m.ForeignKey(DutyNotice, on_delete=P, null=True, related_name="moves")
    planned = m.DateTimeField()
    deadline = m.DateField()
    facts = m.JSONField()
    reference = m.CharField(max_length=100, blank=True)
    arc = m.CharField(max_length=80, blank=True)
    last_at = m.DateTimeField(null=True)
    duty_date = m.DateField(null=True)
    discharged_at = m.DateTimeField(null=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "arc"], condition=~m.Q(arc=""), name="unique_excise_arc"
            ),
            m.UniqueConstraint(
                fields=["notice"],
                condition=~m.Q(state__in=["rejected", "void"]),
                name="excise_notice_accounted_once",
            ),
        ]
        indexes = [
            m.Index(fields=["workspace", "state", "deadline"]),
            m.Index(fields=["workspace", "holder", "duty_date"]),
        ]


class ExciseItem(Record):
    move = m.ForeignKey(ExciseMove, on_delete=P, related_name="lines")
    cargo = m.ForeignKey(CargoLine, on_delete=P, related_name="excise_lines")
    position = m.PositiveIntegerField()
    product = m.CharField(max_length=40)
    unit = m.CharField(max_length=12)
    quantity = m.DecimalField(max_digits=16, decimal_places=3)
    credit = m.DecimalField(max_digits=17, decimal_places=3)
    accepted = m.DecimalField(max_digits=16, decimal_places=3, default=0)
    taxable = m.DecimalField(max_digits=16, decimal_places=3, default=0)
    levy = m.DecimalField(max_digits=17, decimal_places=3, default=0)
    basis = m.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["position"]
        constraints = [m.UniqueConstraint(fields=["move", "cargo"], name="one_excise_cargo_claim")]


class ExciseEvent(Record):
    move = m.ForeignKey(ExciseMove, on_delete=P, related_name="events")
    kind = m.CharField(max_length=20)
    at = m.DateTimeField()
    actor = m.ForeignKey(Membership, on_delete=P)
    state = m.CharField(max_length=16)
    reference = m.CharField(max_length=140, blank=True)
    evidence = m.CharField(max_length=300)
    data = m.JSONField(default=dict)

    class Meta:
        ordering = ["-pk"]


class ExciseReturn(Reviewed):
    jurisdiction = m.CharField(max_length=2)
    holder = m.CharField(max_length=80)
    facility = m.CharField(max_length=100)
    currency = m.CharField(max_length=3)
    start = m.DateField()
    end = m.DateField()
    due = m.DateField()
    moves = m.ManyToManyField(ExciseMove, related_name="returns")
    data = m.JSONField()
    digest = m.CharField(max_length=64)
    gross = m.DecimalField(max_digits=17, decimal_places=3)
    credits = m.DecimalField(max_digits=17, decimal_places=3)
    adjustment = m.DecimalField(max_digits=17, decimal_places=3, default=0)
    basis = m.CharField(max_length=300, blank=True)
    prior = m.ForeignKey("self", on_delete=P, null=True, related_name="replacements")
    filed_at = m.DateTimeField(null=True)
    receipt = m.CharField(max_length=140, blank=True)
    channel = m.CharField(max_length=180, blank=True)
    result_at = m.DateTimeField(null=True)
    authority = m.CharField(max_length=140, blank=True)
    result = m.CharField(max_length=300, blank=True)
    paid_on = m.DateField(null=True)
    settlement = m.CharField(max_length=140, blank=True)
    payment = m.CharField(max_length=300, blank=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "holder", "jurisdiction", "receipt"],
                condition=~m.Q(receipt=""),
                name="one_excise_receipt",
            ),
        ]

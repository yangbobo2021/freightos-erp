# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..controls.models import Reviewed
from ..models import CargoLine, Customer, Membership, Record
from ..supply.models import Product

P = m.PROTECT


class TariffBook(Reviewed):
    code = m.CharField(max_length=36)
    jurisdiction = m.CharField(max_length=2)
    flow = m.CharField(max_length=12)
    edition = m.CharField(max_length=80)
    source = m.CharField(max_length=300)
    valid_from = m.DateField()
    valid_until = m.DateField()
    format = m.CharField(max_length=12)
    checksum = m.CharField(max_length=64)
    rows = m.PositiveIntegerField()
    usable = m.PositiveIntegerField()

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "code", "edition"], name="unique_tariff_edition"
            ),
            m.UniqueConstraint(
                fields=["workspace", "code"],
                condition=m.Q(state="active"),
                name="one_active_schedule",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "jurisdiction", "flow"])]


class TariffFile(Record):
    book = m.OneToOneField(TariffBook, on_delete=P, related_name="archive")
    payload = m.BinaryField()


class TariffItem(Record):
    book = m.ForeignKey(TariffBook, on_delete=P, related_name="items")
    code = m.CharField(max_length=14)
    description = m.TextField()
    hierarchy = m.TextField(blank=True)
    unit = m.CharField(max_length=120, blank=True)
    usable = m.BooleanField(default=True)
    note = m.TextField(blank=True)
    detail = m.JSONField(default=dict)

    class Meta:
        constraints = [m.UniqueConstraint(fields=["book", "code"], name="one_code_per_schedule")]
        indexes = [m.Index(fields=["workspace", "code"])]


class Classification(Reviewed):
    owner = m.ForeignKey(Customer, on_delete=P, related_name="classifications")
    product = m.ForeignKey(Product, on_delete=P, null=True, related_name="classifications")
    sku = m.CharField(max_length=80)
    name = m.CharField(max_length=200)
    material = m.CharField(max_length=300)
    purpose = m.CharField(max_length=300)
    features = m.CharField(max_length=600, blank=True)
    origin = m.CharField(max_length=2)
    category = m.CharField(max_length=16)
    jurisdiction = m.CharField(max_length=2)
    flow = m.CharField(max_length=12)
    item = m.ForeignKey(TariffItem, on_delete=P, related_name="classifications")
    valid_from = m.DateField()
    valid_until = m.DateField()
    reference = m.CharField(max_length=180, blank=True)
    kind = m.CharField(max_length=16)
    permits = m.CharField(max_length=300, blank=True)
    rationale = m.CharField(max_length=800)
    suggestion = m.JSONField(default=dict)
    correction = m.CharField(max_length=300, blank=True)
    prior = m.ForeignKey("self", null=True, on_delete=P, related_name="replacements")
    approved_at = m.DateTimeField(null=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["owner", "sku", "origin", "jurisdiction", "flow"],
                condition=m.Q(state="active"),
                name="one_current_goods_code",
            ),
        ]
        indexes = [m.Index(fields=["owner", "state", "jurisdiction", "flow"])]


class CodeBinding(Record):
    classification = m.ForeignKey(Classification, on_delete=P, related_name="bindings")
    cargo = m.ForeignKey(CargoLine, on_delete=P, related_name="codes")
    previous = m.CharField(max_length=16, blank=True)
    cargo_version = m.PositiveIntegerField()
    copied = m.BooleanField(default=False)
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)
    superseded = m.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["classification", "cargo"],
                condition=m.Q(superseded=""),
                name="one_link_per_classification",
            )
        ]

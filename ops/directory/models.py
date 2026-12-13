# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.core.validators import RegexValidator
from django.db import models as m
from django.db.models.functions import Lower

from ..models import PORT, Customer, Membership, Numbered, Record
from ..movement import Category

P = m.PROTECT


class DirectorySite(Numbered):
    party = m.ForeignKey(Customer, on_delete=P, related_name="sites")
    label = m.CharField(max_length=100)
    uses = m.JSONField(default=list)
    country = m.CharField(max_length=2)
    place = m.CharField(max_length=5, blank=True, validators=[PORT])
    time_zone = m.CharField(max_length=64)
    region = m.CharField(max_length=100, blank=True)
    city = m.CharField(max_length=100)
    postal = m.CharField(max_length=24, blank=True)
    address = m.CharField(max_length=300)
    contact = m.CharField(max_length=80, blank=True)
    email = m.EmailField(blank=True)
    phone = m.CharField(max_length=48, blank=True)
    phone_country = m.CharField(max_length=2, blank=True)
    international = m.CharField(max_length=48, blank=True, editable=False)
    notes = m.CharField(max_length=500, blank=True)
    active = m.BooleanField(default=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint("party", Lower("label"), name="org_site_name"),
        ]


class CargoProfile(Numbered):
    customer = m.ForeignKey(
        Customer, on_delete=P, related_name="cargo_profiles", null=True, blank=True
    )
    sku = m.CharField(max_length=80)
    goods = m.CharField(max_length=200)
    translation = m.CharField(max_length=200, blank=True)
    category = m.CharField(max_length=16, choices=Category, default=Category.GENERAL)
    hs_code = m.CharField(
        max_length=16,
        blank=True,
        validators=[RegexValidator(r"^[A-Z0-9.-]{4,16}$", "请核对归类资料。")],
    )
    country = m.CharField(max_length=2, blank=True)
    package_type = m.CharField(max_length=24, blank=True)
    length_cm = m.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    width_cm = m.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    height_cm = m.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    temp_min = m.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    temp_max = m.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    notes = m.CharField(max_length=500, blank=True)
    active = m.BooleanField(default=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint("workspace", "customer", Lower("sku"), name="org_item_sku"),
            m.UniqueConstraint(
                "workspace", Lower("sku"), condition=m.Q(customer=None), name="common_item_sku"
            ),
        ]


class NameDecision(Record):
    source = m.ForeignKey(Customer, on_delete=P, related_name="checks_as_source")
    keeper = m.ForeignKey(Customer, on_delete=P, related_name="checks_as_keeper")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    decision = m.CharField(max_length=12)
    evidence = m.CharField(max_length=400)
    basis = m.JSONField()
    revoked_at = m.DateTimeField(null=True)
    revoked_by = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    reason = m.CharField(max_length=400, blank=True)

    class Meta:
        indexes = [m.Index(fields=["workspace", "source", "keeper"])]
        constraints = [
            m.CheckConstraint(condition=~m.Q(source=m.F("keeper")), name="different_parties"),
            m.UniqueConstraint(
                fields=["source"],
                condition=m.Q(decision="duplicate", revoked_at=None),
                name="assign_one_keeper",
            ),
        ]

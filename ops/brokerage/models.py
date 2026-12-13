# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..dossiers.models import Dossier
from ..models import Customer, Document, Membership, Numbered, Record, Shipment

P = m.PROTECT


class BrokerCase(Numbered):
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="broker_cases")
    broker = m.ForeignKey(Customer, on_delete=P, related_name="broker_cases")
    identity = m.JSONField()
    side = m.CharField(max_length=8)
    country = m.CharField(max_length=2)
    office = m.CharField(max_length=120)
    gate = m.CharField(max_length=16)
    appointed = m.DateTimeField()
    authorization = m.CharField(max_length=300)
    instructions = m.CharField(max_length=900, blank=True)
    due = m.DateField()
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    state = m.CharField(max_length=12, default="collect")
    reference = m.CharField(max_length=120, blank=True)
    revision = m.PositiveIntegerField(default=0)
    last_at = m.DateTimeField()
    receipt = m.JSONField(default=dict, blank=True)
    restrictions = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        indexes = [m.Index(fields=["workspace", "state", "due"])]
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["shipment", "side", "country"],
                condition=~m.Q(state="void"),
                name="live_broker_jurisdiction",
            ),
        ]


class BrokerBundle(Record):
    case = m.ForeignKey(BrokerCase, on_delete=P, related_name="bundles")
    dossier = m.OneToOneField(Dossier, on_delete=P, related_name="broker_bundle")
    requested = m.DateTimeField()
    purpose = m.CharField(max_length=320)

    class Meta:
        ordering = ["pk"]


class BrokerRelease(Record):
    case = m.ForeignKey(BrokerCase, on_delete=P, related_name="releases")
    revision = m.PositiveIntegerField()
    state = m.CharField(max_length=16, default="review")
    authority = m.CharField(max_length=160)
    reference = m.CharField(max_length=120)
    at = m.DateTimeField()
    evidence = m.CharField(max_length=300)
    original = m.ForeignKey(Document, on_delete=P, null=True, related_name="broker_releases")
    basis = m.JSONField()
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    reviewer = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    answer = m.CharField(max_length=300, blank=True)
    checked = m.DateTimeField(null=True)

    class Meta:
        ordering = ["-revision"]
        constraints = [
            m.UniqueConstraint(fields=["case", "revision"], name="broker_release_version"),
            m.UniqueConstraint(
                fields=["case"],
                condition=m.Q(state__in=("review", "released")),
                name="one_current_release",
            ),
        ]


class BrokerNotice(Record):
    case = m.ForeignKey(BrokerCase, on_delete=P, related_name="notices")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    at = m.DateTimeField()
    kind = m.CharField(max_length=16)
    state = m.CharField(max_length=12)
    evidence = m.CharField(max_length=300)
    reference = m.CharField(max_length=120, blank=True)
    origin = m.CharField(max_length=160, blank=True)
    facts = m.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-pk"]

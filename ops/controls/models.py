# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..air.models import AirCredential
from ..models import Membership, Numbered, Record, Shipment

P = m.PROTECT


class Reviewed(Numbered):
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    reviewer = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    evidence = m.CharField(max_length=300)
    decision = m.CharField(max_length=300, blank=True)
    reason = m.CharField(max_length=300, blank=True)
    state = m.CharField(max_length=16, default="draft")

    class Meta(Numbered.Meta):
        abstract = True


class ScreeningList(Reviewed):
    code = m.CharField(max_length=32)
    edition = m.CharField(max_length=80)
    format = m.CharField(max_length=12)
    publisher = m.CharField(max_length=240)
    as_of = m.DateField()
    review_by = m.DateField()
    checksum = m.CharField(max_length=64)
    rows = m.PositiveIntegerField()
    aliases = m.PositiveIntegerField()
    unsearchable = m.PositiveIntegerField(default=0)
    sources = m.JSONField(default=dict)
    fetched = m.BooleanField(default=False)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "code", "edition"], name="one_list_edition"),
            m.UniqueConstraint(
                fields=["workspace", "code"], condition=m.Q(state="active"), name="one_active_list"
            ),
        ]


class ListArchive(Record):
    release = m.OneToOneField(ScreeningList, on_delete=P, related_name="archive")
    payload = m.BinaryField()


class TradeControl(Reviewed):
    code = m.CharField(max_length=32)
    name = m.CharField(max_length=120)
    jurisdiction = m.CharField(max_length=2)
    origin = m.CharField(max_length=2, blank=True)
    destination = m.CharField(max_length=2, blank=True)
    mode = m.CharField(max_length=12, blank=True)
    direction = m.CharField(max_length=16, blank=True)
    category = m.CharField(max_length=16, blank=True)
    hs = m.CharField(max_length=12, blank=True)
    require_parties = m.BooleanField(default=True)
    air_proof = m.BooleanField(default=False)
    measure = m.CharField(max_length=12)
    sources = m.JSONField(default=list)
    threshold = m.PositiveIntegerField(default=86)
    days = m.PositiveIntegerField(default=7)
    through = m.DateField()

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "code"],
                condition=m.Q(state="active"),
                name="one_applicable_control",
            ),
        ]


class Screening(Reviewed):
    controls = m.ManyToManyField(TradeControl, related_name="screenings")
    editions = m.ManyToManyField(ScreeningList, related_name="screenings")
    submitter = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="screenings")
    credential = m.ForeignKey(AirCredential, on_delete=P, related_name="screenings", null=True)
    expiry = m.DateField()
    facts = m.JSONField()
    fingerprint = m.CharField(max_length=64)
    count = m.PositiveIntegerField(default=0)
    permit = m.CharField(max_length=300, blank=True)
    checked_at = m.DateTimeField(null=True)
    prior = m.ForeignKey("self", on_delete=P, related_name="successors", null=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["shipment"],
                condition=m.Q(state__in=("draft", "submitted", "blocked", "verified", "recheck")),
                name="one_current_screen",
            ),
        ]


class PotentialMatch(Record):
    screening = m.ForeignKey(Screening, on_delete=P, related_name="matches")
    release = m.ForeignKey(ScreeningList, on_delete=P, related_name="matches")
    position = m.PositiveIntegerField()
    party = m.JSONField()
    candidate = m.JSONField()
    score = m.PositiveIntegerField()
    method = m.CharField(max_length=20)
    decision = m.CharField(max_length=20, blank=True)
    rationale = m.CharField(max_length=300, blank=True)
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["screening", "position"], name="identified_match")
        ]


class CargoEdition(Reviewed):
    """A workspace's authorized reference for a mode and jurisdiction."""

    code = m.CharField(max_length=32)
    mode = m.CharField(max_length=12)
    jurisdiction = m.CharField(max_length=2, blank=True)
    edition = m.CharField(max_length=80)
    as_of = m.DateField()
    review_by = m.DateField()
    publisher = m.CharField(max_length=240)
    checksum = m.CharField(max_length=64)
    rows = m.PositiveIntegerField()
    payload = m.BinaryField()
    baseline = m.ForeignKey("self", on_delete=P, related_name="updates", null=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "code", "edition"], name="one_cargo_edition"),
            m.UniqueConstraint(
                fields=["workspace", "code"],
                condition=m.Q(state="active"),
                name="one_active_cargo_edition",
            ),
        ]

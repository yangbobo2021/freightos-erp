# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..models import Membership, Numbered, Record

P = m.PROTECT


class CarrierNotice(Numbered):
    """An immutable, office-local original. No business schedule is changed at intake."""

    creator = m.ForeignKey(Membership, on_delete=P, related_name="+")
    owner = m.ForeignKey(Membership, on_delete=P, related_name="+")
    mode = m.CharField(max_length=8)
    state = m.CharField(max_length=12, default="open")
    subject = m.CharField(max_length=250)
    sender = m.CharField(max_length=254, blank=True)
    filename = m.CharField(max_length=200)
    checksum = m.CharField(max_length=64)
    fingerprint = m.CharField(max_length=64)
    data = m.BinaryField()
    sections = m.JSONField()
    due_on = m.DateField()
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.CheckConstraint(
                condition=m.Q(mode__in=("air", "ocean", "pod")), name="notice_service"
            ),
            m.CheckConstraint(
                condition=m.Q(state__in=("open", "posted", "dismissed")), name="notice_stage"
            ),
            m.UniqueConstraint(fields=["workspace", "checksum"], name="carrier_original"),
            m.UniqueConstraint(fields=["workspace", "fingerprint"], name="carrier_content"),
        ]
        indexes = [m.Index(fields=["workspace", "state", "due_on", "-id"])]


class CarrierDecision(Record):
    """One applied change to a single target, with its reviewed impact and resulting tasks."""

    notice = m.ForeignKey(CarrierNotice, on_delete=P, related_name="actions")
    actor = m.ForeignKey(Membership, on_delete=P)
    flight = m.ForeignKey("ops.Flight", null=True, on_delete=P)
    consol = m.ForeignKey("ops.Consol", null=True, on_delete=P)
    method = m.CharField(max_length=24)
    evidence = m.CharField(max_length=300)
    proposal = m.JSONField()
    result = m.JSONField()
    digest = m.CharField(max_length=64)

    class Meta:
        constraints = [
            m.CheckConstraint(
                condition=(
                    m.Q(flight__isnull=False, consol__isnull=True)
                    | m.Q(consol__isnull=False, flight__isnull=True)
                ),
                name="carrier_one_target",
            ),
            m.UniqueConstraint(fields=["notice", "flight"], name="one_change_per_flight"),
            m.UniqueConstraint(fields=["notice", "consol"], name="one_change_per_consol"),
        ]


class CarrierCall(Record):
    """A verified source line for one actual vessel event. Kept off the public timeline."""

    notice = m.ForeignKey(CarrierNotice, on_delete=P, related_name="calls")
    event = m.OneToOneField("ops.VoyageEvent", on_delete=P, related_name="reported_call")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    plan = m.JSONField()
    tasks = m.JSONField(default=list)
    digest = m.CharField(max_length=64)


class ProofReading(Record):
    """Optional, explicit extraction of a single record, never an instruction to post."""

    notice = m.ForeignKey(CarrierNotice, on_delete=P, related_name="proof_readings")
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    row = m.CharField(max_length=40)
    revision = m.PositiveIntegerField()
    engine = m.CharField(max_length=120)
    digest = m.CharField(max_length=64)
    checks = m.JSONField()


class ProofPosting(Record):
    """Immutable audit trail from one source record to one actual handover."""

    notice = m.ForeignKey(CarrierNotice, on_delete=P, related_name="proofs")
    reading = m.ForeignKey(ProofReading, null=True, on_delete=P, related_name="+")
    row = m.CharField(max_length=40)
    event = m.OneToOneField("ops.CarrierEvent", on_delete=P, related_name="proof")
    decision = m.JSONField()
    digest = m.CharField(max_length=64)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["notice", "row"], name="one_handover_per_source_row")
        ]

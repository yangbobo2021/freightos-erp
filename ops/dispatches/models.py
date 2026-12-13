# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..directory.models import DirectorySite
from ..dossiers.models import Dossier
from ..models import Customer, Membership, Numbered, Record, Shipment, Task

P = m.PROTECT


class DispatchNotice(Numbered):
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="dispatch_notices")
    recipient = m.ForeignKey(Customer, on_delete=P, related_name="dispatch_notices")
    audience = m.CharField(max_length=12)
    topic = m.CharField(max_length=16)
    state = m.CharField(max_length=12, default="review")
    revision = m.PositiveIntegerField(default=1)
    due = m.DateField()
    owner = m.ForeignKey(Membership, on_delete=P, related_name="+")
    reference = m.CharField(max_length=120, blank=True)

    class Meta(Numbered.Meta):
        indexes = [m.Index(fields=["workspace", "state", "due"])]
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["shipment", "recipient", "audience", "topic"],
                condition=m.Q(state__in=("review", "ready", "change", "sent")),
                name="one_active_job_notice",
            ),
        ]


class DispatchEdition(Record):
    notice = m.ForeignKey(DispatchNotice, on_delete=P, related_name="editions")
    revision = m.PositiveIntegerField()
    state = m.CharField(max_length=12, default="review")
    lang = m.CharField(max_length=8)
    site = m.ForeignKey(DirectorySite, on_delete=P, null=True, related_name="+")
    pack = m.ForeignKey(Dossier, on_delete=P, null=True, related_name="notices")
    source = m.ForeignKey(Task, on_delete=P, null=True, related_name="+")
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    authority = m.CharField(max_length=300)
    due = m.DateField()
    response_required = m.BooleanField()
    basis = m.JSONField()
    suggestion = m.JSONField()
    subject = m.CharField(max_length=240)
    text = m.TextField()
    addition = m.TextField(blank=True)
    digest = m.CharField(max_length=64)
    reviewer = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    reviewed_at = m.DateTimeField(null=True)
    verdict = m.CharField(max_length=300, blank=True)
    sender = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    sent_at = m.DateTimeField(null=True)
    channel = m.CharField(max_length=16, blank=True)
    reference = m.CharField(max_length=120, blank=True)
    portal = m.ForeignKey("ClientAccess", on_delete=P, null=True, related_name="mailbox")
    hidden_at = m.DateTimeField(null=True)
    proof = m.CharField(max_length=300, blank=True)
    outcome_at = m.DateTimeField(null=True)
    outcome = m.CharField(max_length=16, blank=True)
    reply = m.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-revision"]
        indexes = [m.Index(fields=["workspace", "outcome", "-outcome_at"])]
        constraints = [
            m.UniqueConstraint(fields=["notice", "revision"], name="dispatch_edition"),
            m.UniqueConstraint(
                fields=["workspace", "channel", "reference"],
                condition=~m.Q(reference=""),
                name="dispatch_proof_reference",
            ),
        ]


class DispatchLog(Record):
    edition = m.ForeignKey(DispatchEdition, on_delete=P, related_name="actions")
    actor = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    visitor = m.ForeignKey("ClientAccess", on_delete=P, null=True, related_name="+")
    kind = m.CharField(max_length=16)
    explanation = m.CharField(max_length=300)
    at = m.DateTimeField()

    class Meta:
        ordering = ["-pk"]
        constraints = [
            m.CheckConstraint(
                condition=m.Q(actor=None, visitor__isnull=False)
                | m.Q(actor__isnull=False, visitor=None),
                name="one_notice_actor",
            )
        ]

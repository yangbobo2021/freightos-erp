# SPDX-FileCopyrightText: 2026 yangbobo2021
import uuid

from django.conf import settings
from django.db import models as m

from ..foundation.models import Record, Workspace


class Operation(m.Model):
    uid = m.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    workspace = m.ForeignKey(Workspace, on_delete=m.PROTECT)
    actor = m.ForeignKey(settings.AUTH_USER_MODEL, on_delete=m.PROTECT, null=True)
    username = m.CharField(max_length=150)
    authority = m.JSONField()
    source = m.CharField(max_length=300)
    reasoning = m.TextField(blank=True)
    context = m.JSONField(default=dict)
    events = m.JSONField(default=list)
    happened_at = m.DateTimeField()
    seal = m.CharField(max_length=64)

    class Meta:
        indexes = [m.Index(fields=["workspace", "-happened_at"])]


class FactRevision(m.Model):
    workspace = m.ForeignKey(Workspace, on_delete=m.PROTECT)
    operation = m.ForeignKey(Operation, related_name="revisions", on_delete=m.PROTECT)
    resource = m.CharField(max_length=60)
    target = m.PositiveBigIntegerField()
    ordinal = m.PositiveIntegerField()
    before = m.JSONField(null=True)
    after = m.JSONField(null=True)
    previous = m.CharField(max_length=64, blank=True)
    seal = m.CharField(max_length=64)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=("workspace", "resource", "target", "ordinal"), name="fact_revision_sequence"
            )
        ]
        indexes = [m.Index(fields=["workspace", "resource", "-id"])]


class EvidencePolicy(Record):
    storage = m.CharField(max_length=16, default="database")
    archive_days = m.PositiveIntegerField(null=True)
    retention_days = m.PositiveIntegerField(null=True)
    immutable = m.BooleanField(default=False)

    class Meta:
        constraints = [m.UniqueConstraint(fields=["workspace"], name="one_evidence_policy")]


class Original(Record):
    uid = m.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    resource = m.CharField(max_length=60)
    target = m.PositiveBigIntegerField()
    slot = m.CharField(max_length=40)
    filename = m.CharField(max_length=512)
    mime = m.CharField(max_length=160)
    size = m.PositiveBigIntegerField()
    sha256 = m.CharField(max_length=64)
    payload = m.BinaryField(null=True)
    location = m.JSONField(default=dict)
    archived_at = m.DateTimeField(null=True)
    hold = m.CharField(max_length=400, blank=True)
    retention_until = m.DateTimeField(null=True)
    pending = m.JSONField(default=dict)
    disposed_at = m.DateTimeField(null=True)

    class Meta:
        indexes = [
            m.Index(fields=["workspace", "resource", "target", "slot", "sha256"]),
            m.Index(fields=["workspace", "disposed_at", "retention_until"]),
        ]


class Custody(Record):
    item = m.ForeignKey(Original, on_delete=m.PROTECT, related_name="custody")
    action = m.CharField(max_length=24)
    actor = m.ForeignKey(settings.AUTH_USER_MODEL, on_delete=m.PROTECT, null=True)
    reason = m.CharField(max_length=400)
    details = m.JSONField(default=dict)


class OperationEvent(m.Model):
    operation = m.ForeignKey(Operation, related_name="audit_links", on_delete=m.PROTECT)
    event = m.OneToOneField("ops.Audit", related_name="trail", on_delete=m.PROTECT)

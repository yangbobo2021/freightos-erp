# SPDX-FileCopyrightText: 2026 yangbobo2021
import uuid

from django.db import models as m

from ..foundation.models import Membership, Record


class WorkThread(Record):
    uid = m.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    owner = m.ForeignKey(Membership, on_delete=m.PROTECT)
    role = m.CharField(max_length=12)
    grant = m.PositiveIntegerField()
    title = m.CharField(max_length=160)
    scope = m.CharField(max_length=12)
    state = m.CharField(max_length=16, default="active")
    view = m.JSONField(default=dict)
    draft = m.JSONField(default=dict)
    steps = m.JSONField(default=list)
    step = m.PositiveSmallIntegerField(default=0)
    floor = m.PositiveIntegerField(default=1)
    memory = m.JSONField(default=dict)
    proposal = m.UUIDField(null=True)
    context_at = m.PositiveIntegerField(default=1)

    class Meta:
        indexes = [m.Index(fields=["workspace", "owner", "state", "-updated_at"])]


class WorkTurn(Record):
    thread = m.ForeignKey(WorkThread, related_name="turns", on_delete=m.PROTECT)
    sequence = m.PositiveIntegerField()
    actor = m.ForeignKey(Membership, on_delete=m.PROTECT)
    role = m.CharField(max_length=12)
    grant = m.PositiveIntegerField()
    kind = m.CharField(max_length=16)
    instruction = m.TextField(blank=True)
    reply = m.JSONField(default=dict)
    snapshot = m.JSONField(default=dict)
    proposal = m.UUIDField(null=True)
    operation = m.UUIDField(null=True)
    request_key = m.UUIDField(null=True)
    input_hash = m.CharField(max_length=64, blank=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["thread", "sequence"], name="thread_single_step"),
            m.UniqueConstraint(fields=["actor", "request_key"], name="thread_single_request"),
        ]
        indexes = [
            m.Index(fields=["workspace", "operation"]),
            m.Index(fields=["workspace", "proposal"]),
        ]


class WorkReference(Record):
    turn = m.ForeignKey(WorkTurn, related_name="references", on_delete=m.PROTECT)
    kind = m.CharField(max_length=80)
    target = m.PositiveBigIntegerField()
    observed = m.PositiveIntegerField()
    facts = m.JSONField(default=dict)
    seal = m.CharField(max_length=64, blank=True)
    originals = m.JSONField(default=list)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["turn", "kind", "target"], name="one_turn_source")
        ]
        indexes = [m.Index(fields=["workspace", "kind", "target", "-id"])]

# SPDX-FileCopyrightText: 2026 yangbobo2021
import uuid

from django.db import models as m

from ..foundation.models import Membership, Record


class ActionProposal(Record):
    uid = m.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    owner = m.ForeignKey(Membership, on_delete=m.PROTECT)
    grant_version = m.PositiveIntegerField()
    role = m.CharField(max_length=12)
    office_version = m.PositiveIntegerField()
    request_key = m.UUIDField()
    channel = m.CharField(max_length=16)
    action = m.CharField(max_length=96)
    target = m.PositiveBigIntegerField(null=True)
    target_version = m.PositiveIntegerField(null=True)
    arguments = m.JSONField()
    purpose = m.CharField(max_length=600, blank=True)
    context = m.JSONField(default=dict)
    preview = m.JSONField()
    basis = m.CharField(max_length=64)
    fingerprint = m.CharField(max_length=64)
    status = m.CharField(default="proposed", max_length=20)
    expires_at = m.DateTimeField()
    result = m.JSONField(default=dict)
    operation = m.UUIDField(null=True, unique=True)
    executed_at = m.DateTimeField(null=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["owner", "request_key"], name="single_action_proposal")
        ]
        indexes = [
            m.Index(fields=["workspace", "owner", "status", "-id"]),
            m.Index(fields=["workspace", "action", "target"]),
        ]

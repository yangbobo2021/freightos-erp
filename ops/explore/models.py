# SPDX-FileCopyrightText: 2026 yangbobo2021
import uuid

from django.db import models as m

from ..foundation.models import Membership, Record


class BusinessView(Record):
    uid = m.UUIDField(unique=True, default=uuid.uuid4, editable=False)
    owner = m.ForeignKey(Membership, on_delete=m.PROTECT)
    owner_role = m.CharField(max_length=12)
    grant = m.PositiveIntegerField()
    title = m.CharField(max_length=100)
    key = m.CharField(max_length=320)
    parameters = m.JSONField()
    audience = m.CharField(max_length=12, default="private")
    team = m.ForeignKey("ops.DeskTeam", on_delete=m.PROTECT, null=True)
    archived = m.BooleanField(default=False)
    result_hash = m.CharField(max_length=64)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["owner", "grant", "key"],
                condition=m.Q(archived=False),
                name="business_view_owner_title",
            ),
            m.CheckConstraint(
                condition=m.Q(audience="team", team__isnull=False)
                | m.Q(audience__in=("office", "private"), team=None),
                name="view_audience_has_team",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "archived", "audience"])]


class ViewSnapshot(Record):
    definition = m.ForeignKey(BusinessView, on_delete=m.PROTECT, related_name="snapshots")
    revision = m.PositiveIntegerField()
    parameters = m.JSONField()
    audience = m.CharField(max_length=12)
    team = m.ForeignKey("ops.DeskTeam", on_delete=m.PROTECT, null=True)
    result_hash = m.CharField(max_length=64)
    document = m.JSONField(default=dict)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["definition", "revision"], name="one_snapshot_per_view_edition"
            )
        ]


class ViewPin(Record):
    member = m.ForeignKey(Membership, on_delete=m.PROTECT)
    grant = m.PositiveIntegerField()
    definition = m.ForeignKey(BusinessView, on_delete=m.PROTECT, related_name="pins")
    active = m.BooleanField(default=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["definition", "member", "grant"], name="view_pin_per_reader")
        ]


class BusinessConcept(Record):
    """An office-owned, versioned definition. Fact revisions retain prior editions."""

    title = m.CharField(max_length=80)
    name_key = m.CharField(max_length=320)
    summary = m.CharField(max_length=320)
    parameters = m.JSONField()
    team = m.ForeignKey("ops.DeskTeam", on_delete=m.PROTECT, null=True)
    roles = m.JSONField(default=list)
    editor = m.ForeignKey(Membership, on_delete=m.PROTECT)
    result_hash = m.CharField(max_length=64)
    counts = m.JSONField()
    active = m.BooleanField(default=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["workspace", "name_key"],
                condition=m.Q(active=True),
                name="office_term_name",
            )
        ]
        indexes = [m.Index(fields=["workspace", "active", "title"])]

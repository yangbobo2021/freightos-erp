# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..controls.models import Reviewed
from ..entries.models import Entry, EntryRevision
from ..models import Document, Membership, Numbered, Record

P = m.PROTECT


class BorderProfile(Reviewed):
    code = m.CharField(max_length=32)
    edition = m.CharField(max_length=60)
    jurisdiction = m.CharField(max_length=2)
    flow = m.CharField(max_length=8)
    mode = m.CharField(max_length=12, blank=True)
    channel = m.CharField(max_length=20)
    authority = m.CharField(max_length=180)
    recipient = m.CharField(max_length=180)
    source = m.CharField(max_length=600)
    valid_from = m.DateField()
    valid_until = m.DateField()
    mandatory = m.BooleanField(default=False)
    fields = m.JSONField(default=list)
    documents = m.JSONField(default=list)
    code_digits = m.PositiveSmallIntegerField(default=0)
    digest = m.CharField(max_length=64)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "code", "edition"], name="border_profile_edition"
            ),
            m.UniqueConstraint(
                fields=["workspace", "code"],
                condition=m.Q(state="active"),
                name="border_profile_active",
            ),
            m.CheckConstraint(
                condition=m.Q(valid_from__lte=m.F("valid_until")), name="valid_border_profile_dates"
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "jurisdiction", "flow"])]


class Filing(Numbered):
    profile = m.ForeignKey(BorderProfile, on_delete=P, related_name="filings")
    entry = m.ForeignKey(Entry, on_delete=P, related_name="filings")
    revision = m.ForeignKey(EntryRevision, on_delete=P, related_name="filings")
    state = m.CharField(max_length=20, default="draft")
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    editor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)
    reviewer = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    decision = m.CharField(max_length=300, blank=True)
    reviewed_at = m.DateTimeField(null=True)
    payload = m.JSONField(default=dict)
    proposal = m.JSONField(default=dict)
    digest = m.CharField(max_length=64, blank=True)
    change_reason = m.CharField(max_length=300, blank=True)
    authority_ref = m.CharField(max_length=120, blank=True)
    submitted_at = m.DateTimeField(null=True)
    released_at = m.DateTimeField(null=True)
    cleared_at = m.DateTimeField(null=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["entry"],
                condition=~m.Q(
                    state__in=["abandoned", "refused", "cancelled", "replaced", "returned"]
                ),
                name="one_open_filing",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "profile"])]


class FilingSource(Record):
    filing = m.ForeignKey(Filing, on_delete=P, related_name="sources")
    document = m.ForeignKey(Document, on_delete=P, related_name="filing_sources")
    file_version = m.PositiveIntegerField()
    checksum = m.CharField(max_length=64)
    purpose = m.CharField(max_length=140)

    class Meta:
        ordering = ["pk"]
        constraints = [
            m.UniqueConstraint(fields=["filing", "document"], name="filing_source_unique")
        ]


class FilingEvent(Record):
    filing = m.ForeignKey(Filing, on_delete=P, related_name="events")
    kind = m.CharField(max_length=24)
    previous = m.CharField(max_length=20)
    result = m.CharField(max_length=20)
    at = m.DateTimeField()
    message_id = m.CharField(max_length=120)
    authority_ref = m.CharField(max_length=120, blank=True)
    channel = m.CharField(max_length=20, default="manual")
    code = m.CharField(max_length=40, blank=True)
    source_digest = m.CharField(max_length=64, blank=True)
    document = m.ForeignKey(Document, on_delete=P, null=True, related_name="customs_events")
    file_version = m.PositiveIntegerField(null=True)
    evidence = m.CharField(max_length=300)
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    status = m.CharField(max_length=16, default="recorded")
    reviewer = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    reviewed_at = m.DateTimeField(null=True)
    decision = m.CharField(max_length=300, blank=True)
    fingerprint = m.CharField(max_length=64)

    class Meta:
        ordering = ["pk"]
        constraints = [
            m.UniqueConstraint(
                fields=["filing", "message_id"],
                condition=~m.Q(status="declined"),
                name="one_message_per_filing",
            ),
            m.UniqueConstraint(
                fields=["filing"], condition=m.Q(status="review"), name="one_pending_decision"
            ),
        ]

# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..borders.models import Filing, FilingEvent
from ..controls.models import Reviewed
from ..models import Membership, Numbered, Record

P = m.PROTECT
ACTIVE = ("draft", "approved", "sending", "uncertain", "sent")


class CDSTransmission(Reviewed):
    filing = m.ForeignKey(Filing, on_delete=P, related_name="cds_transmissions")
    environment = m.CharField(max_length=15)
    api_version = m.CharField(max_length=6)
    contract = m.CharField(max_length=64)
    xml = m.TextField()
    checksum = m.CharField(max_length=64)
    facts = m.JSONField()
    lrn = m.CharField(max_length=22)
    reviewed_at = m.DateTimeField(null=True)
    started_at = m.DateTimeField(null=True)
    finished_at = m.DateTimeField(null=True)
    http_status = m.PositiveIntegerField(null=True)
    response_digest = m.CharField(max_length=64, blank=True)
    conversation = m.CharField(max_length=64, blank=True)
    resolution = m.CharField(max_length=300, blank=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["filing"],
                condition=m.Q(state__in=ACTIVE),
                name="one_active_cds_transmission",
            ),
            m.UniqueConstraint(
                fields=["workspace", "environment", "lrn"],
                condition=m.Q(state__in=ACTIVE),
                name="unique_cds_lrn",
            ),
            m.UniqueConstraint(
                fields=["workspace", "environment", "conversation"],
                condition=~m.Q(conversation=""),
                name="unique_cds_conversation",
            ),
        ]


class CDSNotice(Numbered):
    transmission = m.ForeignKey(CDSTransmission, on_delete=P, related_name="notices")
    reference = m.CharField(max_length=90)
    source = m.CharField(max_length=12)
    received_by = m.ForeignKey(Membership, on_delete=P, related_name="+")
    received_at = m.DateTimeField(null=True)
    checksum = m.CharField(max_length=64, blank=True)
    xml = m.BinaryField(default=bytes)
    state = m.CharField(max_length=20, default="fetching")
    issues = m.CharField(max_length=600, blank=True)
    parts = m.JSONField(default=list)
    cursor = m.PositiveIntegerField(default=0)
    next_at = m.DateTimeField(null=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["transmission", "reference"], name="one_cds_notice"),
        ]
        indexes = [m.Index(fields=["workspace", "state", "next_at"])]


class CDSAction(Record):
    notice = m.ForeignKey(CDSNotice, on_delete=P, related_name="actions")
    position = m.PositiveIntegerField()
    edition = m.PositiveIntegerField(default=0)
    message = m.CharField(max_length=120, blank=True)
    target = m.CharField(max_length=24)
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)
    event = m.OneToOneField(FilingEvent, on_delete=P, null=True, related_name="cds_action")

    class Meta:
        ordering = ["pk"]
        constraints = [m.UniqueConstraint(fields=["notice", "position"], name="one_cds_action")]

# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..borders.models import Filing
from ..controls.models import Reviewed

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

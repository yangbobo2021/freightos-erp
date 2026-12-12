# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..controls.models import Reviewed
from ..models import Membership
from ..transit.models import TransitEvent, TransitMovement

P = m.PROTECT


class TransitChannel(Reviewed):
    movement = m.ForeignKey(TransitMovement, on_delete=P, related_name="ncts_channels")
    local = m.CharField(max_length=35)
    remote = m.CharField(max_length=35)
    trader = m.CharField(max_length=17)
    zone = m.CharField(max_length=64)
    authorization = m.CharField(max_length=80, blank=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["movement"],
                condition=m.Q(state__in=["draft", "active"]),
                name="transit_channel_live",
            ),
        ]


class TransitMessage(Reviewed):
    channel = m.ForeignKey(TransitChannel, on_delete=P, related_name="packets")
    inbound = m.BooleanField(default=True)
    message_type = m.CharField(max_length=6)
    identifier = m.CharField(max_length=35)
    sender = m.CharField(max_length=35)
    recipient = m.CharField(max_length=35)
    prepared = m.CharField(max_length=32)
    received = m.DateTimeField()
    effective = m.DateTimeField()
    original = m.TextField()
    checksum = m.CharField(max_length=64)
    spec = m.CharField(max_length=30)
    details = m.JSONField()
    movement_version = m.PositiveIntegerField()
    event = m.ForeignKey(TransitEvent, on_delete=P, null=True, related_name="notices")
    external = m.CharField(max_length=120, blank=True)
    handed = m.DateTimeField(null=True)
    clerk = m.ForeignKey(Membership, null=True, on_delete=P, related_name="+")
    proof = m.CharField(max_length=300, blank=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "sender", "identifier"], name="transit_message_key"
            ),
            m.UniqueConstraint(fields=["workspace", "checksum"], name="transit_wire_checksum"),
            m.UniqueConstraint(
                fields=["channel", "message_type"],
                condition=m.Q(inbound=False, state__in=["draft", "checked", "handed"]),
                name="ncts_outgoing_pending",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "message_type"])]

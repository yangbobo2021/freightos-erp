# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..controls.models import Reviewed
from ..models import Customer, Membership, Record
from ..rail.models import RailEvent, RailTrain

P = m.PROTECT


class RailChannel(Reviewed):
    train = m.ForeignKey(RailTrain, on_delete=P, related_name="channels")
    partner = m.ForeignKey(Customer, on_delete=P, related_name="rail_channels")
    protocol = m.CharField(max_length=24)
    agreement = m.CharField(max_length=140)
    local = m.CharField(max_length=40)
    remote = m.CharField(max_length=40)
    service = m.CharField(max_length=40)
    profile = m.JSONField()
    basis = m.CharField(max_length=64)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["train", "protocol", "local", "remote", "agreement"],
                condition=m.Q(state__in=("draft", "active")),
                name="rail_channel_open",
            ),
        ]


class RailPacket(Reviewed):
    channel = m.ForeignKey(RailChannel, on_delete=P, related_name="packets")
    inbound = m.BooleanField()
    sender = m.CharField(max_length=40)
    recipient = m.CharField(max_length=40)
    identifier = m.CharField(max_length=255)
    message = m.CharField(max_length=32)
    reference = m.ForeignKey("self", on_delete=P, null=True, related_name="replies")
    original = m.TextField()
    checksum = m.CharField(max_length=64)
    edition = m.CharField(max_length=40)
    prepared = m.DateTimeField()
    received = m.DateTimeField()
    details = m.JSONField()
    event = m.ForeignKey(RailEvent, on_delete=P, null=True, related_name="packets")
    sent = m.DateTimeField(null=True)
    dispatch = m.CharField(max_length=140, blank=True)
    by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    proof = m.CharField(max_length=300, blank=True)
    ack = m.CharField(max_length=24, blank=True)
    result = m.CharField(max_length=24, blank=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "sender", "identifier"], name="rail_message_once"
            ),
            m.UniqueConstraint(fields=["workspace", "checksum"], name="rail_checksum_once"),
            m.UniqueConstraint(
                fields=["channel", "message", "event"],
                condition=m.Q(inbound=False, state__in=("draft", "ready", "sent", "accepted")),
                name="rail_movement_packet_once",
            ),
            m.UniqueConstraint(
                fields=["channel", "dispatch"], condition=~m.Q(dispatch=""), name="rail_outbox_once"
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "message"])]


class RailResponse(Record):
    packet = m.ForeignKey(RailPacket, on_delete=P, related_name="decisions")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    notice = m.OneToOneField(RailPacket, on_delete=P, null=True, related_name="applied_response")
    decision = m.CharField(max_length=20)
    at = m.DateTimeField()
    reference = m.CharField(max_length=255)
    counterparty = m.CharField(max_length=140)
    evidence = m.CharField(max_length=300)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["packet", "reference"], name="rail_response_once")
        ]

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


class RailMailbox(Reviewed):
    carrier = m.ForeignKey(Customer, on_delete=P, related_name="rail_mailboxes")
    profile = m.CharField(max_length=20)
    usage = m.CharField(max_length=8)
    sender = m.CharField(max_length=15)
    application = m.CharField(max_length=12)
    qualifier = m.CharField(max_length=2)
    zone = m.CharField(max_length=64)
    agreement = m.CharField(max_length=140)
    separator = m.CharField(max_length=12)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "profile", "usage", "sender"],
                condition=m.Q(state__in=("draft", "active")),
                name="rail_mailbox_unique",
            ),
        ]


class RailInstruction(Reviewed):
    account = m.ForeignKey(RailMailbox, on_delete=P, related_name="instructions")
    note = m.ForeignKey("ops.RailNote", on_delete=P, related_name="instructions")
    domain = m.CharField(max_length=64)
    interchange = m.CharField(max_length=9)
    batch = m.CharField(max_length=9)
    transaction = m.CharField(max_length=9)
    terms = m.JSONField()
    summary = m.JSONField()
    original = m.TextField()
    checksum = m.CharField(max_length=64)
    generated = m.DateTimeField()
    sent = m.DateTimeField(null=True)
    external = m.CharField(max_length=100, blank=True)
    clerk = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    proof = m.CharField(max_length=300, blank=True)
    functional = m.CharField(max_length=8, blank=True)
    outcome = m.CharField(max_length=12, blank=True)
    outcome_at = m.DateTimeField(null=True)
    resolution = m.JSONField(default=dict)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "domain", "interchange"], name="rail_interchange_once"
            ),
            m.UniqueConstraint(fields=["workspace", "domain", "batch"], name="rail_group_once"),
            m.UniqueConstraint(
                fields=["account", "external"],
                condition=~m.Q(external=""),
                name="rail_dispatch_ref",
            ),
            m.UniqueConstraint(
                fields=["account", "note"],
                condition=m.Q(state__in=("draft", "ready", "sent", "attention", "accepted")),
                name="rail_original_once",
            ),
        ]


class RailAdvice(Reviewed):
    instruction = m.ForeignKey(RailInstruction, on_delete=P, related_name="notices")
    domain = m.CharField(max_length=64)
    interchange = m.CharField(max_length=9)
    batch = m.CharField(max_length=9)
    transaction = m.CharField(max_length=9)
    message = m.CharField(max_length=3)
    status = m.CharField(max_length=8)
    received = m.DateTimeField()
    original = m.TextField()
    checksum = m.CharField(max_length=64)
    facts = m.JSONField()

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "domain", "interchange"], name="rail_reply_once"
            ),
            m.UniqueConstraint(
                fields=["instruction", "message"],
                condition=m.Q(state__in=("draft", "applied")),
                name="rail_live_advice",
            ),
        ]


class RailHandover(Reviewed):
    note = m.ForeignKey("ops.RailNote", on_delete=P, related_name="handovers")
    partner = m.ForeignKey(Customer, on_delete=P, related_name="rail_handovers")
    channel = m.CharField(max_length=24)
    agreement = m.CharField(max_length=200)
    mandate = m.CharField(max_length=220)
    coverage = m.JSONField()
    authority = m.JSONField()
    source = m.CharField(max_length=64)
    checksum = m.CharField(max_length=64)
    file = m.BinaryField()
    format = m.CharField(max_length=16)
    issued = m.DateTimeField()
    sent = m.DateTimeField(null=True)
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    reference = m.CharField(max_length=100, blank=True)
    dispatch = m.JSONField(default=dict)
    cancellation = m.JSONField(default=dict)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["note"],
                condition=m.Q(
                    state__in=("draft", "ready", "sent", "disputed", "matched", "accepted")
                ),
                name="rail_one_handover",
            ),
            m.UniqueConstraint(
                fields=["workspace", "partner", "channel", "reference"],
                condition=~m.Q(reference=""),
                name="rail_handover_once",
            ),
        ]


class RailOriginal(Reviewed):
    handover = m.ForeignKey(RailHandover, on_delete=P, related_name="originals")
    document = m.ForeignKey("ops.Document", on_delete=P, null=True, related_name="rail_originals")
    checksum = m.CharField(max_length=64)
    file = m.BinaryField()
    format = m.CharField(max_length=16)
    findings = m.JSONField()
    report = m.CharField(max_length=64)
    reference = m.CharField(max_length=100)
    received = m.DateTimeField()
    counterparty = m.CharField(max_length=140)
    custody = m.CharField(max_length=300)
    signature = m.CharField(max_length=240)
    approved = m.DateTimeField(null=True)
    supplement = m.CharField(max_length=300, blank=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(fields=["handover", "reference"], name="rail_original_reply_id"),
            m.UniqueConstraint(
                fields=["handover"],
                condition=m.Q(state__in=("draft", "matched", "accepted")),
                name="rail_review_copy",
            ),
            m.UniqueConstraint(
                fields=["workspace", "checksum"],
                condition=m.Q(state__in=("draft", "matched", "accepted")),
                name="rail_live_copy_hash",
            ),
        ]


class RailEcn(Reviewed):
    note = m.ForeignKey("ops.RailNote", on_delete=P, related_name="ecn_links")
    partner = m.ForeignKey(Customer, on_delete=P, related_name="ecn_links")
    agreement = m.CharField(max_length=180)
    usage = m.CharField(max_length=1)
    side = m.CharField(max_length=12)
    local = m.CharField(max_length=4)
    remote = m.CharField(max_length=4)
    own = m.CharField(max_length=4)
    other = m.CharField(max_length=4)
    dossier = m.CharField(max_length=19)
    terms = m.JSONField()
    basis = m.CharField(max_length=64)
    edition = m.IntegerField(default=-1)
    payload = m.CharField(max_length=64, blank=True)
    last_at = m.DateTimeField(null=True)
    exchanged = m.DateTimeField(null=True)
    termination = m.JSONField(default=dict)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "usage", "dossier"],
                condition=~m.Q(state="rejected"),
                name="rail_ecn_dossier_unique",
            ),
            m.UniqueConstraint(
                fields=["note", "usage"],
                condition=~m.Q(state__in=("rejected", "void")),
                name="rail_ecn_contract_once",
            ),
        ]


class RailEcnMessage(Reviewed):
    agreement = m.ForeignKey(RailEcn, on_delete=P, related_name="messages")
    inbound = m.BooleanField()
    usage = m.CharField(max_length=1)
    sender = m.CharField(max_length=4)
    identifier = m.CharField(max_length=13)
    message = m.CharField(max_length=5)
    reference = m.CharField(max_length=18)
    edition = m.PositiveSmallIntegerField()
    prepared = m.DateTimeField()
    received = m.DateTimeField()
    original = m.TextField()
    checksum = m.CharField(max_length=64)
    payload = m.CharField(max_length=64)
    facts = m.JSONField()
    reply_to = m.ForeignKey("self", on_delete=P, related_name="replies", null=True)
    dispatch = m.JSONField(default=dict)
    sent = m.DateTimeField(null=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "sender", "usage", "identifier"],
                name="rail_ecn_interchange_once",
            ),
            m.UniqueConstraint(
                fields=["workspace", "sender", "usage", "reference"], name="rail_ecn_message_once"
            ),
            m.UniqueConstraint(
                fields=["agreement"],
                condition=m.Q(state__in=("draft", "ready")),
                name="rail_one_ecn_pending",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "message"])]

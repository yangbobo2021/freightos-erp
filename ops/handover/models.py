# SPDX-FileCopyrightText: 2026 yangbobo2021
from uuid import uuid4

from django.db import models

from ..models import Customer, Numbered, Workspace


class OfficeLink(Numbered):
    """An invitation can be claimed only for the named destination, then needs confirmation."""

    code = models.UUIDField(default=uuid4, unique=True, editable=False)
    kind = models.CharField(max_length=10)
    state = models.CharField(max_length=10, default="invited")
    opened = models.JSONField()
    target = models.CharField(max_length=24)
    country = models.CharField(max_length=2)
    destination = models.ForeignKey(
        Workspace, on_delete=models.PROTECT, null=True, related_name="incoming_links"
    )
    alias = models.CharField(max_length=22, blank=True)
    received = models.JSONField(default=dict)
    recipient_agent = models.ForeignKey(
        Customer, on_delete=models.PROTECT, related_name="link_as_recipient"
    )
    sender_agent = models.ForeignKey(
        Customer, on_delete=models.PROTECT, null=True, related_name="link_as_sender"
    )
    offer = models.JSONField()
    accepted = models.JSONField(default=dict)
    until = models.DateField()
    claim_by = models.DateTimeField()

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            models.UniqueConstraint(
                fields=["destination", "alias"],
                condition=models.Q(destination__isnull=False),
                name="link_local_alias",
            ),
            models.CheckConstraint(
                condition=~models.Q(workspace=models.F("destination")), name="link_other_office"
            ),
        ]


class OfficeTransfer(Numbered):
    """Private draft until an independent lead releases this exact projection."""

    link = models.ForeignKey(OfficeLink, on_delete=models.PROTECT, related_name="transfers")
    shipment = models.ForeignKey(
        "ops.Shipment", on_delete=models.PROTECT, null=True, related_name="+"
    )
    consol = models.ForeignKey("ops.Consol", on_delete=models.PROTECT, null=True, related_name="+")
    previous = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, related_name="successors"
    )
    revision = models.PositiveIntegerField(default=1)
    current = models.BooleanField(default=False)
    state = models.CharField(max_length=12, default="draft")
    mode = models.CharField(max_length=12)
    reference = models.CharField(max_length=22)
    size = models.PositiveSmallIntegerField()
    digest = models.CharField(max_length=64)
    payload = models.JSONField()
    basis = models.JSONField()
    author = models.ForeignKey("ops.Membership", on_delete=models.PROTECT, related_name="+")
    reviewer = models.ForeignKey(
        "ops.Membership", on_delete=models.PROTECT, null=True, related_name="+"
    )
    released = models.DateTimeField(null=True)
    answered = models.DateTimeField(null=True)
    receipt = models.CharField(max_length=22, blank=True)
    result = models.CharField(max_length=18, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            models.CheckConstraint(
                condition=(
                    models.Q(shipment__isnull=True, consol__isnull=False)
                    | models.Q(shipment__isnull=False, consol__isnull=True)
                ),
                name="transfer_one_source",
            ),
            models.CheckConstraint(
                condition=(models.Q(current=False) | models.Q(released__isnull=False)),
                name="transfer_published",
            ),
        ]
        indexes = [
            models.Index(fields=["link", "-released"]),
            models.Index(fields=["workspace", "state", "-id"]),
        ]


class ExchangeHouse(models.Model):
    """Scoped local references are never part of the other company's projection."""

    transfer = models.ForeignKey(OfficeTransfer, on_delete=models.PROTECT, related_name="houses")
    source = models.ForeignKey(
        "ops.Shipment", on_delete=models.PROTECT, related_name="outbound_transfers"
    )
    arrival = models.ForeignKey(
        "ops.Shipment", on_delete=models.PROTECT, related_name="inbound_transfers", null=True
    )
    position = models.PositiveSmallIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["transfer", "source"], name="exchange_source_once"),
            models.UniqueConstraint(fields=["transfer", "arrival"], name="transfer_arrival_once"),
            models.UniqueConstraint(fields=["transfer", "position"], name="transfer_house_order"),
        ]


class OfficeArrival(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    transfer = models.OneToOneField(
        OfficeTransfer, on_delete=models.PROTECT, related_name="arrival"
    )
    actor = models.ForeignKey("ops.Membership", on_delete=models.PROTECT, related_name="+")
    method = models.CharField(max_length=16)
    record = models.JSONField()
    evidence = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)


class ExchangeFile(models.Model):
    transfer = models.ForeignKey(OfficeTransfer, on_delete=models.PROTECT, related_name="files")
    house = models.ForeignKey(ExchangeHouse, on_delete=models.PROTECT)
    slot = models.PositiveSmallIntegerField()
    issue = models.ForeignKey("ops.Handover", on_delete=models.PROTECT)
    item = models.ForeignKey("ops.Deliverable", on_delete=models.PROTECT)
    result = models.CharField(max_length=12, blank=True)
    document = models.ForeignKey(
        "ops.Document", on_delete=models.PROTECT, null=True, related_name="received_files"
    )
    decided = models.DateTimeField(null=True)
    receipt = models.CharField(max_length=22, blank=True)
    posted = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["transfer", "slot"], name="exchange_one_file_per_slot"),
            models.UniqueConstraint(
                fields=["issue", "item"], name="exchange_one_delivery_per_item"
            ),
        ]


class ExchangeEvent(models.Model):
    house = models.ForeignKey(ExchangeHouse, on_delete=models.PROTECT, related_name="updates")
    milestone = models.ForeignKey("ops.Milestone", on_delete=models.PROTECT)
    notice = models.CharField(max_length=22)
    stage = models.CharField(max_length=16)
    day = models.DateField()
    zone = models.CharField(max_length=64)
    sent = models.DateTimeField(auto_now_add=True)
    checked = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["house", "milestone"], name="exchange_one_update_per_stage_event"
            )
        ]

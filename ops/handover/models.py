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

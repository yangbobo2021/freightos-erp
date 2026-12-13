# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.conf import settings
from django.db import models as m

from ..models import Customer, Membership, Numbered, Record, Shipment

P = m.PROTECT


class ClientAccess(Numbered):
    customer = m.ForeignKey(Customer, on_delete=P, related_name="portal_access")
    username = m.CharField(max_length=120)
    contact = m.CharField(max_length=90)
    user = m.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=P, related_name="portal_access", null=True
    )
    scope = m.CharField(max_length=12)
    permissions = m.JSONField(default=list)
    state = m.CharField(max_length=12, default="invited")
    until = m.DateField()
    creator = m.ForeignKey(Membership, on_delete=P, related_name="+")
    verified_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    claimed_at = m.DateTimeField(null=True)
    verified_at = m.DateTimeField(null=True)
    revoked_at = m.DateTimeField(null=True)

    class Meta(Numbered.Meta):
        indexes = [m.Index(fields=["workspace", "customer", "state"])]
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["customer", "username"],
                condition=~m.Q(state="revoked"),
                name="live_client_grant",
            ),
        ]


class ClientInvite(m.Model):
    access = m.OneToOneField(ClientAccess, on_delete=m.CASCADE, related_name="invitation")
    digest = m.CharField(max_length=64, unique=True)
    expires_at = m.DateTimeField()


class ClientShipment(Record):
    access = m.ForeignKey(ClientAccess, on_delete=P, related_name="selected")
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="portal_shares")
    granted_by = m.ForeignKey(Membership, on_delete=P, related_name="+")
    ended_at = m.DateTimeField(null=True)
    ended_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["access", "shipment"],
                condition=m.Q(ended_at__isnull=True),
                name="current_client_shipment",
            )
        ]


class ClientActivity(Record):
    access = m.ForeignKey(ClientAccess, on_delete=P, related_name="history")
    actor = m.ForeignKey(settings.AUTH_USER_MODEL, on_delete=P, related_name="+")
    action = m.CharField(max_length=28)
    evidence = m.CharField(max_length=300)
    snapshot = m.JSONField()

    class Meta:
        ordering = ["-pk"]


class ClientWrite(m.Model):
    access = m.ForeignKey(ClientAccess, on_delete=P, related_name="+")
    key = m.UUIDField()
    fingerprint = m.CharField(max_length=64)
    response = m.JSONField()
    status = m.PositiveSmallIntegerField()
    created_at = m.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [m.UniqueConstraint(fields=["access", "key"], name="client_write_once")]


class PaperRequest(Numbered):
    access = m.ForeignKey(ClientAccess, on_delete=P, related_name="papers")
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="client_papers")
    owner = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    kind = m.CharField(max_length=20)
    message = m.CharField(max_length=600, blank=True)
    due = m.DateField()
    revision = m.PositiveIntegerField(default=0)
    state = m.CharField(max_length=16, default="requested")
    closure = m.CharField(max_length=300, blank=True)
    closed_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    closed_at = m.DateTimeField(null=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=("shipment", "access", "kind"),
                condition=m.Q(state__in=("requested", "received", "change")),
                name="single_pending_customer_file",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "due"])]


class PaperIssue(Record):
    request = m.ForeignKey(PaperRequest, on_delete=P, related_name="issues")
    revision = m.PositiveIntegerField()
    note = m.CharField(max_length=300, blank=True)
    filename = m.CharField(max_length=200)
    checksum = m.CharField(max_length=64)
    mime = m.CharField(max_length=80)
    size = m.PositiveIntegerField()
    data = m.BinaryField()
    text = m.TextField(blank=True)
    decision = m.CharField(max_length=16, blank=True)
    reply = m.CharField(max_length=300, blank=True)
    decided_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    decided_at = m.DateTimeField(null=True)
    document = m.OneToOneField("Document", on_delete=P, related_name="from_customer", null=True)

    class Meta:
        ordering = ["-revision"]
        constraints = [
            m.UniqueConstraint(fields=("request", "revision"), name="customer_file_version"),
            m.UniqueConstraint(fields=("request", "checksum"), name="customer_file_correction"),
        ]


class ClientRate(Record):
    access = m.ForeignKey(ClientAccess, on_delete=P, related_name="prices")
    tariff = m.ForeignKey("TariffRevision", on_delete=P, related_name="shares")
    shared_by = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)
    until = m.DateField()
    presentation = m.JSONField()
    hidden_at = m.DateTimeField(null=True)
    hidden_by = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    reason = m.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["access", "tariff"], condition=m.Q(hidden_at=None), name="one_visible_price"
            )
        ]
        indexes = [m.Index(fields=["workspace", "access", "until"])]


class ClientQuestion(Record):
    enquiry = m.ForeignKey("Enquiry", on_delete=P, related_name="questions")
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    message = m.CharField(max_length=1500)
    answered = m.ForeignKey("EnquiryReply", on_delete=P, related_name="questions", null=True)

    class Meta:
        ordering = ["-pk"]
        indexes = [m.Index(fields=["workspace", "enquiry", "answered"])]

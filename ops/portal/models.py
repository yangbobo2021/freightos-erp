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
    case = m.ForeignKey("ServiceCase", on_delete=P, related_name="papers", null=True)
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
            m.UniqueConstraint(
                fields=("case",),
                condition=m.Q(case__isnull=False, state__in=("requested", "received", "change")),
                name="single_pending_case_file",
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


class FreightRequest(Numbered):
    access = m.ForeignKey(ClientAccess, on_delete=P, related_name="bookings")
    customer = m.ForeignKey(Customer, on_delete=P, related_name="+")
    reference = m.CharField(max_length=120)
    normalized = m.CharField(max_length=360)
    release = m.ForeignKey("QuoteRelease", on_delete=P, null=True, related_name="orders")
    shipment = m.OneToOneField(Shipment, on_delete=P, null=True, related_name="client_order")
    state = m.CharField(max_length=16, default="submitted")
    revision = m.PositiveIntegerField(default=1)
    origin = m.CharField(max_length=5)
    destination = m.CharField(max_length=5)
    mode = m.CharField(max_length=16)
    ready_on = m.DateField()
    deliver_by = m.DateField(null=True)
    owner = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    evidence = m.CharField(max_length=300, blank=True)
    withdrawal = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["customer", "normalized"],
                condition=m.Q(state__in=("submitted", "change", "opened")),
                name="live_client_reference",
            ),
            m.UniqueConstraint(
                fields=["release"],
                condition=m.Q(state__in=("submitted", "change", "opened")),
                name="one_active_quote_request",
            ),
            m.CheckConstraint(
                condition=m.Q(state="opened", shipment__isnull=False, owner__isnull=False)
                | m.Q(state__in=("submitted", "change", "withdrawn", "declined"), shipment=None),
                name="valid_client_request",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "ready_on"])]


class FreightVersion(Record):
    request = m.ForeignKey(FreightRequest, on_delete=P, related_name="editions")
    revision = m.PositiveIntegerField()
    instructions = m.TextField(max_length=4000, blank=True)
    cargo = m.JSONField()
    extracted = m.JSONField(default=dict)
    checksum = m.CharField(max_length=64)
    answer = m.CharField(max_length=300, blank=True)
    result = m.CharField(max_length=16, blank=True)
    answered_at = m.DateTimeField(null=True)
    answered_by = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")

    class Meta:
        ordering = ["-revision"]
        constraints = [
            m.UniqueConstraint(fields=["request", "revision"], name="client_order_history")
        ]


class ClientLoad(Numbered):
    shipment = m.ForeignKey(Shipment, on_delete=P, related_name="client_loads")
    access = m.ForeignKey(ClientAccess, on_delete=P, related_name="loads")
    state = m.CharField(max_length=16, default="draft")
    revision = m.PositiveIntegerField(default=0)
    draft = m.JSONField(default=dict, blank=True)
    owner = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    closing_note = m.CharField(max_length=300, blank=True)
    reopening = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["shipment", "access"], name="packing_per_contact"),
            m.UniqueConstraint(
                fields=["shipment"],
                condition=m.Q(state__in=("submitted", "change", "accepted")),
                name="one_current_packing",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "-updated_at"])]


class LoadEdition(Record):
    load = m.ForeignKey(ClientLoad, on_delete=P, related_name="editions")
    revision = m.PositiveIntegerField()
    manifest = m.JSONField()
    checksum = m.CharField(max_length=64)
    answer = m.CharField(max_length=300, blank=True)
    result = m.CharField(max_length=16, blank=True)
    processed = m.DateTimeField(null=True)
    reviewer = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    approved = m.JSONField(default=dict, blank=True)
    revoked_at = m.DateTimeField(null=True)
    revoked_by = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    revoked_note = m.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-revision"]
        constraints = [
            m.UniqueConstraint(fields=["load", "revision"], name="unique_client_load_rev")
        ]


class FinancialDelivery(Numbered):
    portal = m.ForeignKey(ClientAccess, on_delete=P, related_name="+")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    original = m.JSONField()
    digest = m.CharField(max_length=64)
    received_at = m.DateTimeField(null=True)
    hidden_at = m.DateTimeField(null=True)
    hidden_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        abstract = True


class BillDelivery(FinancialDelivery):
    bill = m.ForeignKey("ops.FreightBill", on_delete=P, related_name="deliveries")
    response_days = m.PositiveSmallIntegerField()

    class Meta(FinancialDelivery.Meta):
        constraints = [
            *FinancialDelivery.Meta.constraints,
            m.UniqueConstraint(
                fields=["portal", "bill"], condition=m.Q(hidden_at=None), name="one_bill_delivery"
            ),
        ]
        indexes = [m.Index(fields=["workspace", "portal", "-created_at"])]


class StatementDelivery(FinancialDelivery):
    statement = m.ForeignKey("ops.StatementEdition", on_delete=P, related_name="deliveries")
    status = m.CharField(max_length=12, default="pending")
    latest = m.ForeignKey("self", null=True, on_delete=P, related_name="previous")

    class Meta(FinancialDelivery.Meta):
        constraints = [
            *FinancialDelivery.Meta.constraints,
            m.UniqueConstraint(
                fields=["portal", "statement"],
                condition=m.Q(hidden_at=None),
                name="one_statement_delivery",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "portal", "-created_at"])]


class StatementReply(Record):
    delivery = m.ForeignKey(StatementDelivery, on_delete=P, related_name="replies")
    actor = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    kind = m.CharField(max_length=12)
    note = m.CharField(max_length=600, blank=True)
    evidence = m.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["pk"]


class ReceiptAdvice(Numbered):
    portal = m.ForeignKey(ClientAccess, on_delete=P, related_name="advice", null=True)
    captured_for = m.ForeignKey(Customer, on_delete=P, related_name="+", null=True)
    entered_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    capture = m.JSONField(default=dict, blank=True)

    def effective_state(self, applied):
        if not self.remittance_id:
            return self.state
        return "confirmed" if applied == self.amount else "partial" if applied else "reversed"

    @property
    def customer(self):
        return self.captured_for if self.captured_for_id else self.portal.customer

    currency = m.CharField(max_length=3)
    amount = m.DecimalField(max_digits=19, decimal_places=3)
    paid_on = m.DateField()
    reference = m.CharField(max_length=100)
    identity = m.CharField(max_length=64)
    sender = m.CharField(max_length=160)
    note = m.CharField(max_length=600, blank=True)
    state = m.CharField(max_length=12, default="pending")
    filename = m.CharField(max_length=200, blank=True)
    size = m.PositiveIntegerField(default=0)
    checksum = m.CharField(max_length=64, blank=True)
    data = m.BinaryField(null=True)
    text = m.TextField(blank=True)
    mime = m.CharField(max_length=160, blank=True)
    remittance = m.OneToOneField(
        "ops.Remittance", on_delete=P, null=True, related_name="client_advice"
    )
    reviewer = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    decision = m.DateTimeField(null=True)
    evidence = m.CharField(max_length=300, blank=True)
    reply = m.CharField(max_length=600, blank=True)
    assessment = m.JSONField(default=dict, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.CheckConstraint(condition=m.Q(amount__gt=0), name="positive_advice"),
            m.CheckConstraint(
                condition=(
                    m.Q(portal__isnull=False, captured_for__isnull=True, entered_by__isnull=True)
                    | m.Q(
                        portal__isnull=True,
                        captured_for__isnull=False,
                        entered_by__isnull=False,
                        size__gt=0,
                    )
                ),
                name="one_advice_source",
            ),
            m.UniqueConstraint(
                fields=["workspace", "identity"],
                condition=m.Q(state__in=("pending", "posted", "linked")),
                name="advice_distinct_payer_reference",
            ),
        ]
        indexes = [
            m.Index(fields=["workspace", "state", "-created_at"]),
            m.Index(fields=["portal", "-created_at"]),
        ]


class AdviceBill(Record):
    advice = m.ForeignKey(ReceiptAdvice, on_delete=P, related_name="items")
    delivery = m.ForeignKey(BillDelivery, on_delete=P, related_name="advice", null=True)
    captured_bill = m.ForeignKey("ops.FreightBill", on_delete=P, related_name="+", null=True)

    @property
    def bill(self):
        return self.captured_bill if self.captured_bill_id else self.delivery.bill

    amount = m.DecimalField(max_digits=19, decimal_places=3)
    observed = m.DecimalField(max_digits=19, decimal_places=3)

    class Meta:
        ordering = ["pk"]
        constraints = [
            m.UniqueConstraint(fields=["advice", "delivery"], name="advice_single_invoice"),
            m.UniqueConstraint(
                fields=["advice", "captured_bill"], name="advice_distinct_internal_bill"
            ),
            m.CheckConstraint(
                condition=(
                    m.Q(delivery__isnull=False, captured_bill__isnull=True)
                    | m.Q(delivery__isnull=True, captured_bill__isnull=False)
                ),
                name="one_advice_bill_source",
            ),
            m.CheckConstraint(condition=m.Q(amount__gt=0), name="positive_advice_allocation"),
        ]

# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..models import Charge, Membership, Numbered, Record


class ReceivableRun(Numbered):
    actor = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+")
    issue_on = m.DateField()
    cutoff = m.DateField()
    evidence = m.CharField(max_length=300)
    submitted = m.BooleanField()
    bills_count = m.PositiveSmallIntegerField()
    lines_count = m.PositiveIntegerField()
    criteria = m.JSONField()
    totals = m.JSONField()
    snapshot = m.JSONField()
    digest = m.CharField(max_length=64)


class FreightBill(Numbered):
    run = m.ForeignKey(
        ReceivableRun, on_delete=m.PROTECT, related_name="bills", null=True, editable=False
    )
    direction = m.CharField(max_length=2, choices=[("AR", "应收"), ("AP", "应付")])
    party = m.CharField(max_length=160)
    currency = m.CharField(max_length=3)
    state = m.CharField(max_length=12, default="draft")
    edition = m.PositiveIntegerField(default=1)
    reference = m.CharField(max_length=100)
    identity = m.CharField(max_length=64, blank=True)
    issue_on = m.DateField()
    due_on = m.DateField()
    office = m.JSONField()
    address = m.CharField(max_length=400, blank=True)
    tax_id = m.CharField(max_length=90, blank=True)
    memo = m.TextField(max_length=1600, blank=True)
    evidence = m.CharField(max_length=300, blank=True)
    preparer = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+")
    reviewer = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+", null=True)
    submitted_at = m.DateTimeField(null=True)
    approved_at = m.DateTimeField(null=True)
    reason = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "identity"],
                condition=~m.Q(identity=""),
                name="bill_reference_scope",
            ),
            m.CheckConstraint(condition=m.Q(due_on__gte=m.F("issue_on")), name="bill_due_order"),
        ]
        indexes = [
            m.Index(fields=["workspace", "state", "direction", "-issue_on"]),
            m.Index(fields=["workspace", "party", "currency"]),
        ]


class BillProjection(Record):
    """The comparison computed at posting, kept separate from the customer document."""

    bill = m.OneToOneField(FreightBill, on_delete=m.PROTECT, related_name="projection")
    compared = m.JSONField()
    digest = m.CharField(max_length=64)
    confirmed = m.BooleanField()


class BillLine(Record):
    bill = m.ForeignKey(FreightBill, on_delete=m.PROTECT, related_name="lines")
    edition = m.PositiveIntegerField()
    sequence = m.PositiveIntegerField()
    charge = m.ForeignKey(Charge, on_delete=m.PROTECT, related_name="bill_lines")
    charge_version = m.PositiveIntegerField()
    reserved = m.BooleanField(default=True)
    shipment = m.JSONField()
    item = m.CharField(max_length=100)
    estimate = m.DecimalField(max_digits=17, decimal_places=3)
    amount = m.DecimalField(max_digits=17, decimal_places=3)
    tax = m.DecimalField(max_digits=17, decimal_places=3, default=0)
    reason = m.CharField(max_length=300, blank=True)
    note = m.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["sequence"]
        constraints = [
            m.UniqueConstraint(fields=["bill", "edition", "sequence"], name="bill_line_order"),
            m.UniqueConstraint(
                fields=["charge"], condition=m.Q(reserved=True), name="bill_single_reservation"
            ),
            m.CheckConstraint(
                condition=m.Q(amount__gt=0, tax__gte=0, tax__lte=m.F("amount")),
                name="bill_amount_positive",
            ),
        ]


class BillEdition(Record):
    bill = m.ForeignKey(FreightBill, on_delete=m.PROTECT, related_name="history")
    edition = m.PositiveIntegerField()
    header = m.JSONField()

    class Meta:
        constraints = [m.UniqueConstraint(fields=["bill", "edition"], name="unique_bill_edition")]
        ordering = ["-edition"]


class AccountEntry(Record):
    """Signed change in the amount due to or by this office in one currency."""

    charge = m.ForeignKey(Charge, on_delete=m.PROTECT, related_name="postings")
    payment = m.ForeignKey("ops.Payment", on_delete=m.PROTECT, related_name="postings", null=True)
    actor = m.ForeignKey(Membership, on_delete=m.PROTECT, null=True)
    event = m.CharField(max_length=16)
    key = m.CharField(max_length=80)
    effective_on = m.DateField()
    inferred = m.BooleanField(default=False)
    reference = m.CharField(max_length=100)
    delta = m.DecimalField(max_digits=17, decimal_places=3)
    tax_delta = m.DecimalField(max_digits=17, decimal_places=3, default=0)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["charge", "event", "key"], name="account_change_once"),
            m.CheckConstraint(condition=~m.Q(delta=0), name="account_nonzero"),
        ]
        indexes = [m.Index(fields=["workspace", "effective_on", "charge"])]


class BillContact(Record):
    bill = m.ForeignKey(FreightBill, on_delete=m.PROTECT, related_name="contacts")
    event = m.CharField(max_length=16)
    occurred_on = m.DateField()
    channel = m.CharField(max_length=30)
    party = m.CharField(max_length=160)
    reason = m.CharField(max_length=300, blank=True)
    evidence = m.CharField(max_length=300)
    actor = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+", null=True)
    delivery = m.ForeignKey(
        "ops.BillDelivery", on_delete=m.PROTECT, related_name="contacts", null=True
    )
    public_note = m.CharField(max_length=300, blank=True)
    owner = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+", null=True)
    due_on = m.DateField(null=True)

    class Meta:
        ordering = ["-pk"]
        constraints = [
            m.CheckConstraint(
                condition=m.Q(actor__isnull=False) | m.Q(delivery__isnull=False),
                name="bill_contact_source",
            )
        ]


class BillCredit(Numbered):
    supplier_note = m.ForeignKey(
        "ops.SupplierCorrection", on_delete=m.PROTECT, related_name="bill_credits", null=True
    )
    bill = m.ForeignKey(FreightBill, on_delete=m.PROTECT, related_name="credits")
    state = m.CharField(max_length=12, default="pending")
    kind = m.CharField(max_length=12)
    reason = m.CharField(max_length=300)
    reference = m.CharField(max_length=100)
    identity = m.CharField(max_length=64)
    evidence = m.CharField(max_length=300)
    issued_on = m.DateField()
    lines = m.JSONField()
    prepared = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+")
    reviewed = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+", null=True)
    decision = m.CharField(max_length=300, blank=True)
    reviewed_at = m.DateTimeField(null=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "identity"],
                condition=m.Q(state__in=["pending", "approved"]),
                name="bill_credit_unique_ref",
            ),
            m.UniqueConstraint(
                fields=["bill"], condition=m.Q(state="pending"), name="bill_single_credit_request"
            ),
        ]
        ordering = ["-pk"]


class CostAccrual(Numbered):
    charge = m.ForeignKey(Charge, on_delete=m.PROTECT, related_name="accruals")
    state = m.CharField(max_length=12, default="open")
    service_on = m.DateField()
    due_on = m.DateField()
    estimate = m.DecimalField(max_digits=17, decimal_places=3)
    amount = m.DecimalField(max_digits=17, decimal_places=3)
    actor = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+")
    evidence = m.CharField(max_length=300)
    contacts = m.JSONField(default=list)
    closed_on = m.DateField(null=True)
    closed_by = m.ForeignKey(Membership, on_delete=m.PROTECT, null=True, related_name="+")
    reason = m.CharField(max_length=300, blank=True)
    actual = m.DecimalField(max_digits=17, decimal_places=3, null=True)
    invoice = m.CharField(max_length=100, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["charge"], condition=m.Q(state="open"), name="accrue_cost_once"
            ),
            m.CheckConstraint(condition=m.Q(amount__gt=0), name="positive_accrued_cost"),
            m.CheckConstraint(
                condition=m.Q(closed_on__isnull=True) | m.Q(closed_on__gte=m.F("service_on")),
                name="accrual_effective_order",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "due_on"])]


class FundsOrder(Numbered):
    kind = m.CharField(max_length=12)
    state = m.CharField(max_length=12, default="review")
    shipment = m.ForeignKey("ops.Shipment", null=True, on_delete=m.PROTECT, related_name="funds")
    source = m.ForeignKey("self", null=True, on_delete=m.PROTECT, related_name="refunds")
    party = m.CharField(max_length=160)
    direction = m.CharField(max_length=2, choices=[("AR", "应收"), ("AP", "应付")])
    currency = m.CharField(max_length=3)
    amount = m.DecimalField(max_digits=19, decimal_places=3)
    remaining = m.DecimalField(max_digits=19, decimal_places=3, default=0)
    planned_on = m.DateField()
    last_on = m.DateField(null=True)
    reason = m.CharField(max_length=300)
    evidence = m.CharField(max_length=300)
    applicant = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+")
    reviewer = m.ForeignKey(Membership, null=True, on_delete=m.PROTECT, related_name="+")
    reviewed_at = m.DateTimeField(null=True)
    opinion = m.CharField(max_length=300, blank=True)
    cancelled_by = m.ForeignKey(Membership, null=True, on_delete=m.PROTECT, related_name="+")
    cancellation = m.CharField(max_length=300, blank=True)
    cancelled_at = m.DateTimeField(null=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.CheckConstraint(
                condition=m.Q(amount__gt=0, remaining__gte=0, remaining__lte=m.F("amount")),
                name="funds_amounts",
            ),
            m.CheckConstraint(
                condition=m.Q(reviewer=None) | ~m.Q(reviewer=m.F("applicant")),
                name="funds_maker_checker",
            ),
            m.UniqueConstraint(
                fields=["source"],
                condition=m.Q(state__in=("review", "approved")),
                name="open_refund_once",
            ),
        ]
        indexes = [
            m.Index(fields=["workspace", "state", "planned_on"]),
            m.Index(fields=["shipment", "state"]),
        ]


class ReservedPayment(Record):
    order = m.ForeignKey(FundsOrder, on_delete=m.PROTECT, related_name="lines")
    charge = m.ForeignKey(Charge, on_delete=m.PROTECT, related_name="funds_lines")
    charge_version = m.PositiveIntegerField()
    bill = m.ForeignKey(FreightBill, on_delete=m.PROTECT, null=True, related_name="funds_lines")
    bill_version = m.PositiveIntegerField(null=True)
    amount = m.DecimalField(max_digits=17, decimal_places=3)
    open_amount = m.DecimalField(max_digits=17, decimal_places=3)
    active = m.BooleanField(default=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["charge"], condition=m.Q(active=True), name="one_active_payout"
            ),
            m.UniqueConstraint(fields=["order", "charge"], name="one_pending_charge_line"),
            m.CheckConstraint(
                condition=m.Q(amount__gt=0, amount__lte=m.F("open_amount")),
                name="positive_order_line",
            ),
        ]
        ordering = ["id"]


class FundsMovement(Record):
    order = m.ForeignKey(FundsOrder, on_delete=m.PROTECT, related_name="moves")
    remittance = m.OneToOneField("ops.Remittance", on_delete=m.PROTECT, related_name="funds_move")
    kind = m.CharField(max_length=12)
    evidence = m.CharField(max_length=300)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["order"], condition=~m.Q(kind="offset"), name="single_bank_event"
            )
        ]
        ordering = ["id"]


class StatementEdition(Numbered):
    actor = m.ForeignKey(Membership, on_delete=m.PROTECT)
    party = m.CharField(max_length=160)
    currency = m.CharField(max_length=3)
    direction = m.CharField(max_length=2)
    from_on = m.DateField()
    as_of = m.DateField()
    digest = m.CharField(max_length=64)
    payload = m.JSONField()

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(fields=["workspace", "digest"], name="one_statement_revision"),
        ]
        indexes = [m.Index(fields=["workspace", "party", "currency", "direction", "as_of"])]


class CreditControl(Numbered):
    customer = m.ForeignKey("ops.Customer", on_delete=m.PROTECT, related_name="credit_controls")
    customer_name = m.CharField(max_length=160)
    shipment = m.ForeignKey(
        "ops.Shipment", null=True, on_delete=m.PROTECT, related_name="credit_releases"
    )
    previous = m.ForeignKey("self", null=True, on_delete=m.PROTECT, related_name="changes")
    currency = m.CharField(max_length=3)
    state = m.CharField(max_length=14, default="review")
    kind = m.CharField(max_length=12)
    gate = m.CharField(max_length=12, blank=True)
    ceiling = m.DecimalField(max_digits=19, decimal_places=3, default=0)
    grace_days = m.PositiveIntegerField(default=0)
    include_estimates = m.BooleanField(default=True)
    expires = m.DateField(null=True)
    applicant = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+")
    reason = m.CharField(max_length=300)
    evidence = m.CharField(max_length=300)
    reviewer = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+", null=True)
    opinion = m.CharField(max_length=300, blank=True)
    reviewed_at = m.DateTimeField(null=True)
    exposure = m.JSONField(default=dict)
    decision_basis = m.JSONField(default=dict)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["customer", "currency", "state"],
                condition=m.Q(shipment=None, state__in=("review", "active")),
                name="one_live_credit_line",
            ),
            m.UniqueConstraint(
                fields=["shipment", "currency", "gate", "state"],
                condition=m.Q(shipment__isnull=False, state__in=("review", "active")),
                name="one_live_credit_release",
            ),
            m.CheckConstraint(condition=m.Q(ceiling__gte=0), name="credit_limit_nonnegative"),
            m.CheckConstraint(
                condition=m.Q(reviewer=None) | ~m.Q(reviewer=m.F("applicant")),
                name="independent_credit_reviewer",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "customer", "currency"])]


class CollectionAction(Numbered):
    party = m.CharField(max_length=160)
    currency = m.CharField(max_length=3)
    kind = m.CharField(max_length=16)
    occurred_on = m.DateField()
    actor = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+")
    owner = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+")
    next_on = m.DateField(null=True)
    channel = m.CharField(max_length=12, blank=True)
    evidence = m.CharField(max_length=300)
    decision = m.CharField(max_length=300, blank=True)
    promised = m.DecimalField(max_digits=19, decimal_places=3, default=0)
    pay_by = m.DateField(null=True)
    start_after = m.PositiveBigIntegerField(default=0)
    stop_at = m.PositiveBigIntegerField(null=True)
    released = m.CharField(max_length=300, blank=True)
    snapshot = m.JSONField()
    advice = m.JSONField()
    digest = m.CharField(max_length=64)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "party", "currency"],
                condition=m.Q(kind="promise", stop_at=None),
                name="one_current_promise",
            ),
            m.CheckConstraint(
                condition=~m.Q(kind="promise") | m.Q(pay_by__isnull=False, promised__gt=0),
                name="promise_amount_and_day",
            ),
        ]
        indexes = [
            m.Index(fields=["workspace", "party", "currency", "-id"]),
            m.Index(fields=["workspace", "kind", "next_on"]),
        ]


class PeriodReview(Numbered):
    """A close proposal has its own immutable report. Reopens reference a prior close."""

    operation = m.CharField(max_length=8)
    state = m.CharField(max_length=12, default="pending")
    previous = m.ForeignKey("self", on_delete=m.PROTECT, null=True, related_name="later_periods")
    target = m.ForeignKey("self", on_delete=m.PROTECT, null=True, related_name="reopenings")
    through = m.DateField()
    digest = m.CharField(max_length=64)
    summary = m.JSONField()
    applicant = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+")
    reason = m.CharField(max_length=500)
    acknowledged = m.BooleanField(default=False)
    reviewer = m.ForeignKey(Membership, on_delete=m.PROTECT, null=True, related_name="+")
    reviewed_at = m.DateTimeField(null=True)
    decision = m.CharField(max_length=500, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace"],
                condition=m.Q(state="pending"),
                name="period_one_pending_review",
            ),
            m.UniqueConstraint(
                fields=["target"],
                condition=m.Q(state="approved", operation="reopen"),
                name="period_reopen_once",
            ),
            m.CheckConstraint(
                condition=m.Q(operation="close", target=None)
                | m.Q(operation="reopen", target__isnull=False),
                name="period_kind_target",
            ),
            m.CheckConstraint(
                condition=(
                    m.Q(state="pending", reviewer=None, reviewed_at=None)
                    | (
                        m.Q(
                            state__in=["approved", "rejected"],
                            reviewer__isnull=False,
                            reviewed_at__isnull=False,
                        )
                        & ~m.Q(reviewer=m.F("applicant"))
                    )
                    | m.Q(
                        state="withdrawn",
                        reviewer=m.F("applicant"),
                        reviewer__isnull=False,
                        reviewed_at__isnull=False,
                    )
                ),
                name="period_separate_approver",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "operation", "-through"])]


class JournalPage(Record):
    period = m.ForeignKey(PeriodReview, on_delete=m.PROTECT, related_name="pages")
    sequence = m.PositiveIntegerField()
    rows = m.JSONField()

    class Meta:
        constraints = [m.UniqueConstraint(fields=["period", "sequence"], name="journal_page_once")]
        ordering = ["sequence"]


class FeeBasis(Numbered):
    """A financial explanation attached to a job. Never a journal or charge."""

    shipment = m.ForeignKey("ops.Shipment", on_delete=m.PROTECT, related_name="fee_bases")
    direction = m.CharField(max_length=2, choices=[("AR", "应收"), ("AP", "应付")])
    kind = m.CharField(max_length=12)
    anchor = m.ForeignKey(BillLine, null=True, on_delete=m.PROTECT, related_name="fee_bases")
    evidence = m.CharField(max_length=300)
    reason = m.CharField(max_length=300)
    facts = m.JSONField()
    applicant = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+")
    state = m.CharField(max_length=12, default="pending")
    reviewer = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+", null=True)
    opinion = m.CharField(max_length=300, blank=True)
    reviewed_at = m.DateTimeField(null=True)
    revoked_by = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+", null=True)
    revocation = m.CharField(max_length=300, blank=True)
    revoked_at = m.DateTimeField(null=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["shipment", "direction"],
                condition=m.Q(state__in=("pending", "approved")),
                name="active_fee_basis",
            ),
            m.CheckConstraint(
                condition=(
                    m.Q(kind="combined", anchor__isnull=False, direction__in=["AR", "AP"])
                    | m.Q(kind="waived", direction="AR", anchor__isnull=True)
                    | m.Q(kind__in=["internal", "direct"], direction="AP", anchor__isnull=True)
                ),
                name="fee_basis_side",
            ),
            m.CheckConstraint(
                condition=(
                    m.Q(state="pending", reviewer__isnull=True, reviewed_at__isnull=True)
                    | m.Q(state="withdrawn", reviewer=m.F("applicant"), reviewed_at__isnull=False)
                    | (
                        m.Q(
                            state__in=("returned", "approved", "revoked"),
                            reviewer__isnull=False,
                            reviewed_at__isnull=False,
                        )
                        & ~m.Q(reviewer=m.F("applicant"))
                    )
                ),
                name="fee_basis_review",
            ),
            m.CheckConstraint(
                condition=(
                    m.Q(state="revoked", revoked_by__isnull=False, revoked_at__isnull=False)
                    | (
                        ~m.Q(state="revoked")
                        & m.Q(revoked_by__isnull=True, revoked_at__isnull=True)
                    )
                ),
                name="fee_basis_revocation",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "shipment"])]


class Conversion(Record):
    """Two evidenced totals, neither one inferred from a management exchange rate."""

    remittance = m.OneToOneField("ops.Remittance", on_delete=m.PROTECT, related_name="conversion")
    applied_currency = m.CharField(max_length=3)
    applied_amount = m.DecimalField(max_digits=19, decimal_places=3)
    terms = m.CharField(max_length=300)
    evidence = m.CharField(max_length=300)
    digest = m.CharField(max_length=64)

    class Meta:
        constraints = [
            m.CheckConstraint(condition=m.Q(applied_amount__gt=0), name="positive_fx_application")
        ]


class BankShare(Record):
    """This allocation's share of the actual transfer in the bank currency."""

    conversion = m.ForeignKey(Conversion, on_delete=m.PROTECT, related_name="shares")
    payment = m.OneToOneField("ops.Payment", on_delete=m.PROTECT, related_name="bank_share")
    bank_amount = m.DecimalField(max_digits=19, decimal_places=3)

    class Meta:
        constraints = [
            m.CheckConstraint(condition=m.Q(bank_amount__gte=0), name="nonnegative_fx_share")
        ]

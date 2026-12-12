# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..liner.models import PortCall, SpaceRequest, VisitService, Voyage
from ..models import Charge, Customer, Membership, Numbered, Record

P = m.PROTECT


def amount(**kw):
    return m.DecimalField(max_digits=17, decimal_places=3, **kw)


class AgencyAccount(Numbered):
    principal = m.ForeignKey(Customer, on_delete=P, related_name="agency_accounts")
    voyage = m.ForeignKey(Voyage, on_delete=P, related_name="accounts", null=True)
    call = m.ForeignKey(PortCall, on_delete=P, related_name="agency_accounts", null=True)
    reference = m.CharField(max_length=120)
    authority = m.CharField(max_length=300)
    kind = m.CharField(max_length=12)
    currency = m.CharField(max_length=3)
    commission = m.DecimalField(max_digits=7, decimal_places=4, default=0)
    budget = m.JSONField(default=list)
    requested = amount(default=0)
    revision = m.PositiveIntegerField(default=0)
    state = m.CharField(max_length=16, default="draft")
    finalized = m.DateField(null=True)
    final_ref = m.CharField(max_length=120, blank=True)
    confirmation = m.CharField(max_length=300, blank=True)
    balance = amount(default=0)
    prepared_by = m.ForeignKey(Membership, on_delete=P, related_name="+")

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "principal", "reference"], name="agency_account_key"
            ),
            m.UniqueConstraint(
                fields=["workspace", "principal", "final_ref"],
                condition=~m.Q(final_ref=""),
                name="one_agency_final",
            ),
            m.CheckConstraint(
                condition=m.Q(requested__gte=0, commission__gte=0, commission__lte=100),
                name="agency_fee_terms",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "principal", "state", "currency", "finalized"])]


class AgencyReview(Record):
    account = m.ForeignKey(AgencyAccount, on_delete=P, related_name="reviews")
    kind = m.CharField(max_length=10)
    revision = m.PositiveIntegerField()
    snapshot = m.JSONField()
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    request = m.CharField(max_length=300)
    decision = m.CharField(max_length=16, default="open")
    reviewer = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    review = m.CharField(max_length=300, blank=True)
    reviewed_at = m.DateTimeField(null=True)

    class Meta:
        ordering = ["-revision"]
        constraints = [m.UniqueConstraint(fields=["account", "revision"], name="agency_revision")]


class AgencyMovement(Numbered):
    account = m.ForeignKey(AgencyAccount, on_delete=P, related_name="entries")
    party = m.ForeignKey(Customer, on_delete=P, related_name="agency_movements")
    lot = m.ForeignKey(SpaceRequest, on_delete=P, related_name="agency_movements", null=True)
    service = m.ForeignKey(VisitService, on_delete=P, related_name="movements", null=True)
    charge = m.ForeignKey(Charge, on_delete=P, related_name="agency_movements", null=True)
    actor = m.ForeignKey(Membership, on_delete=P)
    reference = m.CharField(max_length=120)
    occurred = m.DateField()
    side = m.CharField(max_length=16)
    budget_line = m.CharField(max_length=40, blank=True)
    label = m.CharField(max_length=140)
    currency = m.CharField(max_length=3)
    original = amount()
    fx = m.DecimalField(max_digits=18, decimal_places=8)
    source = m.CharField(max_length=240, blank=True)
    value = amount()
    evidence = m.CharField(max_length=300)
    bill = m.CharField(max_length=48, blank=True)
    voided = m.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        ordering = ["occurred", "pk"]
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "party", "reference", "side"],
                condition=m.Q(voided=""),
                name="agency_vendor_memo",
            ),
            m.UniqueConstraint(
                fields=["charge"], condition=m.Q(voided=""), name="once_per_forwarder_charge"
            ),
            m.CheckConstraint(
                condition=m.Q(original__gt=0, value__gt=0, fx__gt=0), name="agency_positive"
            ),
        ]


class PrincipalStatement(Numbered):
    principal = m.ForeignKey(Customer, on_delete=P, related_name="agency_statements")
    start = m.DateField()
    end = m.DateField()
    currency = m.CharField(max_length=3)
    due = m.DateField()
    net = amount()
    snapshot = m.JSONField()
    state = m.CharField(max_length=16, default="review")
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)
    reviewer = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    review = m.CharField(max_length=300, blank=True)
    confirmed = m.DateField(null=True)
    reply = m.CharField(max_length=300, blank=True)
    reference = m.CharField(max_length=120, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.CheckConstraint(
                condition=m.Q(end__gte=m.F("start"), due__gte=m.F("end")), name="statement_dates"
            ),
            m.UniqueConstraint(
                fields=["workspace", "principal", "reference"],
                condition=~m.Q(reference=""),
                name="principal_statement_reference",
            ),
        ]


class StatementItem(Record):
    statement = m.ForeignKey(PrincipalStatement, on_delete=P, related_name="items")
    account = m.ForeignKey(AgencyAccount, on_delete=P, related_name="settlements")
    value = amount()
    released = m.BooleanField(default=False)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["account"], condition=m.Q(released=False), name="one_open_statement"
            )
        ]


class PrincipalPayment(Numbered):
    statement = m.ForeignKey(PrincipalStatement, on_delete=P, related_name="payments")
    direction = m.CharField(max_length=2)
    currency = m.CharField(max_length=3)
    amount = amount()
    reference = m.CharField(max_length=120)
    paid = m.DateField()
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+")
    evidence = m.CharField(max_length=300)
    reversal = m.CharField(max_length=300, blank=True)
    reversed_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    reversed_at = m.DateTimeField(null=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "direction", "currency", "reference"],
                name="principal_transfer_reference",
            ),
            m.CheckConstraint(condition=m.Q(amount__gt=0), name="principal_received_amount"),
        ]

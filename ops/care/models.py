# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..models import Charge, Customer, Document, Membership, Numbered, Record, Shipment

P = m.PROTECT
ENDED = ("done", "declined", "void")


class ServiceCase(Numbered):
    customer = m.ForeignKey(Customer, on_delete=P, related_name="service_cases")
    shipment = m.ForeignKey(Shipment, on_delete=P, null=True, related_name="service_cases")
    contact = m.CharField(max_length=160)
    channel = m.CharField(max_length=16)
    reference = m.CharField(max_length=120)
    reference_key = m.CharField(max_length=180)
    kind = m.CharField(max_length=20)
    subject = m.CharField(max_length=130)
    request = m.CharField(max_length=1400)
    due_on = m.DateField()
    state = m.CharField(max_length=16, default="new")
    revision = m.PositiveIntegerField(default=0)
    operator = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    created_by = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    portal = m.ForeignKey("ClientAccess", on_delete=P, related_name="cases", null=True)
    delivered_by = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    delivered_at = m.DateTimeField(null=True)
    resolved_at = m.DateTimeField(null=True)

    class Meta(Numbered.Meta):
        indexes = [m.Index(fields=["workspace", "state", "due_on"])]
        constraints = [
            *Numbered.Meta.constraints,
            m.CheckConstraint(
                condition=m.Q(created_by=None, portal__isnull=False, channel="portal")
                | m.Q(created_by__isnull=False, portal=None),
                name="case_actor",
            ),
            m.UniqueConstraint(
                fields=["workspace", "customer", "reference_key"], name="service_reference"
            ),
            m.CheckConstraint(
                condition=m.Q(state__in=ENDED, resolved_at__isnull=False)
                | (~m.Q(state__in=ENDED) & m.Q(resolved_at=None)),
                name="service_outcome_date",
            ),
        ]


class ServicePlan(Record):
    case = m.ForeignKey(ServiceCase, on_delete=P, related_name="plans")
    revision = m.PositiveIntegerField()
    scope = m.CharField(max_length=900)
    included = m.BooleanField(default=False)
    expiry = m.DateField()
    shipment = m.JSONField()
    customer = m.JSONField()
    costs = m.JSONField(default=list, blank=True)
    public = m.JSONField()
    portal_digest = m.CharField(max_length=64, blank=True)
    internal = m.CharField(max_length=500)
    state = m.CharField(max_length=12, default="review")
    author = m.ForeignKey(Membership, on_delete=P, related_name="+")
    reviewer = m.ForeignKey(Membership, on_delete=P, null=True, related_name="+")
    review = m.CharField(max_length=300, blank=True)
    sent_at = m.DateTimeField(null=True)
    sent_to = m.CharField(max_length=240, blank=True)
    delivery = m.CharField(max_length=300, blank=True)
    decision = m.CharField(max_length=300, blank=True)
    approved_at = m.DateTimeField(null=True)

    class Meta:
        constraints = [m.UniqueConstraint(fields=["case", "revision"], name="service_plan_version")]
        ordering = ["-revision"]


class CaseEvent(Record):
    case = m.ForeignKey(ServiceCase, on_delete=P, related_name="history")
    actor = m.ForeignKey(Membership, on_delete=P, related_name="+", null=True)
    portal = m.ForeignKey("ClientAccess", on_delete=P, related_name="+", null=True)
    message = m.CharField(max_length=900, blank=True)
    previous = m.CharField(max_length=16, blank=True)
    state = m.CharField(max_length=16)
    kind = m.CharField(max_length=20)
    evidence = m.CharField(max_length=900)
    commercial = m.BooleanField(default=False)
    attachment = m.ForeignKey(Document, on_delete=P, null=True, related_name="service_events")
    facts = m.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-pk"]
        constraints = [
            m.CheckConstraint(
                condition=m.Q(actor=None, portal__isnull=False)
                | m.Q(actor__isnull=False, portal=None),
                name="service_message_actor",
            )
        ]


class ServicePosting(Record):
    plan = m.ForeignKey(ServicePlan, on_delete=P, related_name="charges")
    charge = m.OneToOneField(Charge, on_delete=P, related_name="service_posting")
    replaces = m.OneToOneField(Charge, on_delete=P, related_name="service_replacement", null=True)
    position = m.PositiveSmallIntegerField()
    side = m.CharField(max_length=2)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["plan", "position", "side"],
                condition=m.Q(replaces=None),
                name="first_service_posting",
            ),
            m.CheckConstraint(
                condition=~m.Q(charge=m.F("replaces")), name="different_service_charge"
            ),
        ]

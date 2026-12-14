# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Finance-only application records. Remittances expose only the origin identifier."""

from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response

from ..access import FINANCE, positive_id, require
from ..models import Role
from ..money import formatted
from ..records import ReadRecords
from . import funds
from .models import FundsOrder


def describe(o, detail):
    def name(m):
        return m.user.username if m else ""

    def money(v):
        return formatted(v, o.currency)

    data = dict(
        id=o.pk,
        version=o.version,
        number=o.number,
        state=o.state,
        kind=o.kind,
        party=o.party,
        direction=o.direction,
        currency=o.currency,
        amount=money(o.amount),
        remaining=money(o.remaining),
        planned_on=o.planned_on,
        last_on=o.last_on,
        created_at=o.created_at,
        updated_at=o.updated_at,
        applicant=name(o.applicant),
        applicant_id=o.applicant_id,
        reviewer=name(o.reviewer),
        reviewed_at=o.reviewed_at,
        shipment=o.shipment_id,
        job=o.shipment.number if o.shipment_id else "",
        source=o.source_id,
        source_number=o.source.number if o.source_id else "",
        late=o.state in funds.ACTIVE and o.planned_on < timezone.localdate(),
    )
    if detail:
        data.update(
            reason=o.reason,
            evidence=o.evidence,
            opinion=o.opinion,
            cancelled_by=name(o.cancelled_by),
            cancelled_at=o.cancelled_at,
            cancellation=o.cancellation,
            refunds=[
                dict(id=r.pk, number=r.number, state=r.state, amount=money(r.amount))
                for r in o.refunds.all()
            ],
            lines=[
                dict(
                    charge=x.charge_id,
                    number=x.charge.number,
                    job=x.charge.shipment.number if x.charge.shipment_id else "",
                    item=x.charge.item,
                    invoice=x.charge.invoice,
                    bill=x.bill_id,
                    shipment=x.charge.shipment_id,
                    bill_number=x.bill.number if x.bill_id else "",
                    amount=money(x.amount),
                    due=money(x.open_amount),
                    changed=x.active
                    and (
                        x.charge_version != x.charge.version
                        or bool(x.bill_id and x.bill_version != x.bill.version)
                    ),
                )
                for x in o.lines.all()
            ],
            moves=[
                dict(
                    remittance=m.remittance_id,
                    number=m.remittance.number,
                    kind=m.kind,
                    paid_on=m.remittance.paid_on,
                    actor=name(m.remittance.actor),
                    reference=m.remittance.reference,
                    evidence=m.evidence,
                    amount=money(
                        o.amount if hasattr(m.remittance, "conversion") else m.remittance.amount
                    ),
                    bank_currency=m.remittance.currency,
                    bank_amount=formatted(m.remittance.amount, m.remittance.currency),
                    reversed=money(
                        sum(p.amount for p in m.remittance.allocations.all() if p.reversed_reason)
                    ),
                )
                for m in o.moves.all()
            ],
        )
    return data


class Output(serializers.BaseSerializer):
    def to_representation(self, instance):
        return describe(instance, self.context["view"].action != "list")


class Funds(ReadRecords):
    queryset = FundsOrder.objects.select_related(
        "applicant__user", "reviewer__user", "source__shipment", "shipment", "cancelled_by__user"
    )
    commercial_only = True
    write_roles = FINANCE
    serializer_class = Output
    filters = {
        "party": "party",
        "state": "state",
        "currency": "currency",
        "direction": "direction",
        "kind": "kind",
    }
    search_fields = (
        "number",
        "party",
        "shipment__number",
        "lines__charge__shipment__number",
        "lines__charge__invoice",
        "moves__remittance__reference",
        "reason",
    )
    order = ("-id",)

    def get_queryset(self):
        require(self.request, (*FINANCE, Role.AUDITOR))
        query = super().get_queryset()
        if self.action != "list":
            query = query.prefetch_related(
                "lines__bill",
                "lines__charge__shipment",
                "moves__remittance__allocations",
                "moves__remittance__actor__user",
                "moves__remittance__conversion",
                "refunds",
            )
        return query

    def filter_queryset(self, query):
        q = super().filter_queryset(query)
        if self.detail:
            return q
        p = self.request.query_params
        if p.get("pending") == "1":
            q = q.filter(state="review").exclude(applicant=self.request.member)
        if p.get("todo") == "1":
            q = q.filter(state__in=funds.ACTIVE).order_by("planned_on", "id")
        if p.get("late") == "1":
            q = q.filter(state__in=funds.ACTIVE, planned_on__lt=timezone.localdate())
        if p.get("mine") == "1":
            q = q.filter(applicant=self.request.member)
        if pk := p.get("shipment"):
            pk = positive_id(pk)
            q = q.filter(Q(shipment_id=pk) | Q(lines__charge__shipment_id=pk))
        if pk := p.get("bill"):
            q = q.filter(lines__bill_id=positive_id(pk))
        if pk := p.get("charge"):
            q = q.filter(lines__charge_id=positive_id(pk))
        return q.distinct()

    def created(self, obj):
        return Response(self.get_serializer(self.get_queryset().get(pk=obj.pk)).data, status=201)

    def create(self, request):
        return self.created(funds.request_order(request))

    @action(detail=True, methods=["post"])
    def decide(self, request, pk=None):
        o = self.get_object()
        funds.decide(request, o)
        return self.saved(o)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        o = self.get_object()
        funds.cancel(request, o)
        return self.saved(o)

    @action(detail=True, methods=["post"])
    def record(self, request, pk=None):
        o = self.get_object()
        funds.record(request, o)
        return self.saved(o)

    @action(detail=True, methods=["post"])
    def offset(self, request, pk=None):
        o = self.get_object()
        funds.offset(request, o)
        return self.saved(o)

    @action(detail=True, methods=["post"])
    def refund(self, request, pk=None):
        return self.created(funds.refund(request, self.get_object()))

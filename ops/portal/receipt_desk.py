# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Finance-only evidence and posting decisions for incoming payment notifications."""

from django.db.models import Q
from rest_framework import serializers as s
from rest_framework.decorators import action

from ..access import FINANCE, require
from ..models import Role
from ..records import ReadRecords
from ..report_read import consistent_read
from . import advice, matching
from .models import ReceiptAdvice


class ReceiptOutput(s.BaseSerializer):
    def to_representation(self, a):
        detailed = self.context["view"].action != "list"
        data = advice.as_seen(a, detail=detailed, staff=True)
        if detailed:
            data.update(
                evidence=a.evidence,
                text=a.text,
                plan=matching.review(a) if a.state == "pending" else a.assessment,
            )
        return data


class Receipts(ReadRecords):
    commercial_only = True
    write_roles = FINANCE
    serializer_class = ReceiptOutput
    queryset = ReceiptAdvice.objects.all()
    search_fields = (
        "number",
        "reference",
        "portal__customer__name",
        "sender",
        "items__delivery__bill__reference",
    )
    filters = {
        "currency": "currency",
        "bill": "items__delivery__bill_id",
        "customer": "portal__customer_id",
    }

    def get_queryset(self):
        require(self.request, (*FINANCE, Role.AUDITOR))
        return advice.rows(self.request.workspace)

    def filter_queryset(self, qs):
        result = super().filter_queryset(qs)
        if not self.detail:
            selected = {
                "pending": Q(state="pending"),
                "closed": Q(state__in=("withdrawn", "returned")),
                "done": Q(remittance__isnull=False),
                "reversed": Q(remittance__allocations__reversed_reason__gt=""),
            }
            mode = self.request.query_params.get("view")
            if mode:
                result = result.filter(
                    selected[s.ChoiceField(choices=tuple(selected)).run_validation(mode)]
                )
        return result.distinct()

    @consistent_read
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @action(detail=True, methods=["get"])
    def original(self, request, pk=None):
        return advice.download(self.get_object())

    @action(detail=True, methods=["post"])
    def decide(self, request, pk=None):
        obj = self.get_object()
        matching.decide(request, obj)
        return self.saved(obj)

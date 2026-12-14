# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Finance-only evidence and posting decisions for incoming payment notifications."""

from django.db.models import Q
from rest_framework import serializers as s
from rest_framework.decorators import action
from rest_framework.response import Response

from ..access import FINANCE, positive_id, require
from ..models import Role
from ..records import ReadRecords
from ..report_read import consistent_read
from . import advice, matching, remit_mail
from .models import ReceiptAdvice


class ReceiptOutput(s.BaseSerializer):
    def to_representation(self, a):
        detailed = self.context["view"].action != "list"
        data = advice.as_seen(a, detail=detailed, staff=True)
        if detailed:
            data.update(
                evidence=a.evidence,
                capture=a.capture if a.captured_for_id else None,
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
        "items__captured_bill__reference",
        "items__captured_bill__number",
        "items__delivery__bill__number",
        "captured_for__name",
    )
    filters = {
        "currency": "currency",
    }

    def get_queryset(self):
        require(self.request, (*FINANCE, Role.AUDITOR))
        return advice.rows(self.request.workspace)

    def filter_queryset(self, qs):
        result = super().filter_queryset(qs)
        if not self.detail:
            params = self.request.query_params
            if params.get("bill"):
                pk = positive_id(params["bill"])
                result = result.filter(
                    Q(items__delivery__bill_id=pk) | Q(items__captured_bill_id=pk)
                )
            if params.get("customer"):
                pk = positive_id(params["customer"])
                result = result.filter(Q(portal__customer_id=pk) | Q(captured_for_id=pk))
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

    @action(detail=False, methods=["post"], readonly_post=True)
    def extract(self, request):
        return Response(remit_mail.extract(request))

    @action(detail=False, methods=["post"], readonly_post=True)
    @consistent_read
    def assess(self, request):
        return Response(remit_mail.preview(request))

    @action(detail=False, methods=["post"], url_path="register")
    def register_mail(self, request):
        return Response(remit_mail.register(request), status=201)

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

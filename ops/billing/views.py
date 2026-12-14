# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db.models import F, Prefetch, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response

from ..access import FINANCE, Conflict, positive_id, require
from ..models import Role
from ..records import ReadRecords, text_input
from ..report_read import consistent_read
from . import contact, credits, service
from .models import BillCredit, BillLine, FreightBill
from .snapshot import header, line_data, totals


def bill_data(b, detail=True, *, gateway_access=False):
    current = b.state != "cancelled"
    rows = [line_data(r, b.currency, actual=current, bank=detail) for r in b.current_lines]
    data = dict(
        id=b.id,
        **header(b),
        **totals(rows, b.currency),
        open_items=sum(r["state"] == "invoiced" for r in rows),
        updated_at=b.updated_at,
        created_at=b.created_at,
    )
    if detail:
        data["lines"] = rows
        data["run"] = dict(id=b.run_id, number=b.run.number) if b.run_id else None
        data["contacts"] = contact.list_contacts(b)
        data["credits"] = credits.list_credits(b)
        linked = getattr(b, "supplier_link", None)
        data["source"] = linked.source_id if linked else None
        posting = getattr(b, "gateway_posting", None)
        if posting:
            item = dict(adjustment=bool(posting.change_id))
            if gateway_access:
                item.update(
                    number=posting.clearing.number, link=f"/work/hub-clearing/{posting.clearing_id}"
                )
            data["gateway"] = item
        data["history"] = [dict(edition=v.edition, at=v.created_at) for v in b.history.all()]
    else:
        for key in ("memo", "office", "evidence", "reason", "tax_id", "address"):
            data.pop(key)
    return data


class Output(serializers.BaseSerializer):
    def to_representation(self, b):
        return bill_data(
            b,
            detail=self.context["view"].action != "list",
            gateway_access=self.context["request"].member.role in (*FINANCE, Role.AUDITOR),
        )


def bill_query():
    lines = (
        BillLine.objects.filter(edition=F("bill__edition"))
        .select_related("charge__shipment__consol", "charge__service_posting")
        .prefetch_related("charge__payments__bank_share", "charge__payments__remittance")
    )
    return FreightBill.objects.select_related("preparer__user", "reviewer__user").prefetch_related(
        Prefetch("lines", lines, to_attr="current_lines")
    )


class Bills(ReadRecords):
    commercial_only = True
    queryset = bill_query()
    serializer_class = Output
    write_roles = FINANCE
    filters = {"party": "party", "direction": "direction", "currency": "currency", "state": "state"}
    search_fields = (
        "number",
        "party",
        "reference",
        "lines__charge__number",
        "lines__charge__shipment__number",
    )
    order = ("-updated_at", "-id")

    def filter_queryset(self, query):
        q = super().filter_queryset(query)
        if self.detail:
            return q
        params = self.request.query_params
        if pk := params.get("shipment"):
            q = q.filter(lines__charge__shipment_id=positive_id(pk), lines__edition=F("edition"))
        if params.get("pending") == "1":
            q = q.filter(
                Q(state="review") & ~Q(preparer=self.request.member)
                | Q(
                    state="adjusting",
                    pk__in=BillCredit.objects.filter(
                        state="pending", workspace=self.request.workspace
                    )
                    .exclude(prepared=self.request.member)
                    .values("bill_id"),
                )
            )
        if params.get("overdue") == "1":
            q = q.filter(
                state__in=("issued", "held", "adjusting"),
                due_on__lt=timezone.localdate(),
                lines__reserved=True,
                lines__charge__state="invoiced",
            )
        if params.get("open") == "1":
            q = q.filter(
                state__in=("issued", "held", "adjusting"),
                lines__reserved=True,
                lines__charge__state="invoiced",
            )
        if params.get("mine") == "1":
            q = q.filter(Q(preparer=self.request.member) | Q(reviewer=self.request.member))
        return q.distinct()

    @action(detail=True, methods=["get"])
    @consistent_read
    def impact(self, request, pk=None):
        from .impact import assess

        bill = self.get_object()
        if positive_id(request.query_params.get("version")) != bill.version:
            raise Conflict()
        return Response(assess(request, bill))

    @action(detail=True, methods=["get", "post"])
    def portal(self, request, pk=None):
        from ..portal.invoices import manage

        return manage(request, self.get_object())

    @action(detail=True, methods=["post"])
    def contact(self, request, pk=None):
        b = self.get_object()
        contact.update(request, b)
        return self.saved(b)

    @action(detail=True, methods=["post"])
    def credit(self, request, pk=None):
        b = self.get_object()
        credits.propose(request, b)
        return self.saved(b)

    @action(detail=True, methods=["post"])
    def decide(self, request, pk=None):
        b = self.get_object()
        decision = serializers.ChoiceField(
            choices=("approve", "reject", "withdraw")
        ).run_validation(request.data.get("decision"))
        credits.decide(request, b, decision, text_input(request, "reason"))
        return self.saved(b)

    @action(detail=False, methods=["get"])
    def selection(self, request):
        """Re-read selected bills even when a new search hides them."""
        require(request, FINANCE)
        raw = request.query_params.get("ids", "").split(",")
        ids = serializers.ListField(
            child=serializers.IntegerField(min_value=1, max_value=2**63 - 1),
            min_length=1,
            max_length=100,
        ).run_validation(raw)
        if len(set(ids)) != len(ids):
            raise serializers.ValidationError("同一账单只能选择一次。")
        return Response(
            [bill_data(b, detail=False) for b in self.get_queryset().filter(pk__in=ids)]
        )

    @action(detail=False, methods=["get"])
    def candidates(self, request):
        from .candidates import candidates

        return candidates(request)

    def create(self, request):
        b = service.draft(request)
        return Response(bill_data(self.get_queryset().get(pk=b.pk)), status=201)

    @action(detail=True, methods=["post"])
    def edit(self, request, pk=None):
        return self.saved(service.draft(request, self.get_object()))

    @action(detail=True, methods=["post"])
    def submit(self, request, pk=None):
        b = self.get_object()
        service.submit(request, b)
        return self.saved(b)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        b = self.get_object()
        service.review(request, b)
        return self.saved(b)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        b = self.get_object()
        service.review(request, b, text_input(request, "reason"))
        return self.saved(b)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        b = self.get_object()
        service.cancel(request, b, text_input(request, "reason"))
        return self.saved(b)

    @action(detail=True, methods=["get"])
    def edition(self, request, pk=None):
        b = self.get_object()
        edition = positive_id(request.query_params.get("number"))
        old = get_object_or_404(b.history, edition=edition)
        rows = [
            line_data(r, b.currency, actual=False)
            for r in b.lines.select_related("charge").filter(edition=edition)
        ]
        return Response(
            dict(id=b.id, **old.header, **totals(rows, b.currency), lines=rows, at=old.created_at)
        )

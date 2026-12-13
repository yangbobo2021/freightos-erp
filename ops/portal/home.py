# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Rank only work already visible to the contact, linking back to its own workflow."""

from django.db.models import Count, Q, Sum, Window
from django.utils import timezone
from rest_framework.response import Response

from ..billing.models import AccountEntry
from ..money import formatted
from ..report_read import consistent_read
from ..sales.offers import OPEN
from . import (
    inquiries,
    invoice_data,
    mailbox,
    quotes,
    reconciliation,
    reservations,
    services,
    tracking,
)
from .access import ClientEndpoint, permitted
from .models import ClientLoad, PaperRequest, ReceiptAdvice


def tasks(req, today):
    if permitted(req, "track"):
        jobs = tracking.published(req)
        q = mailbox.editions(req).filter(
            Q(response_required=True, outcome="") | Q(pack__state="sent")
        )
        yield "notices", "", q, "notice__number", "due", "pk"
        if permitted(req, "documents"):
            q = PaperRequest.objects.filter(
                workspace=req.workspace,
                access=req.portal,
                shipment__in=jobs,
                state__in=("requested", "change"),
            )
            yield "papers", "action", q, "shipment__number", "due", "pk"
        if permitted(req, "packing"):
            q = ClientLoad.objects.filter(
                workspace=req.workspace,
                access=req.portal,
                shipment__in=jobs,
                state__in=("draft", "change"),
            )
            yield "packing", "action", q, "shipment__number", None, "shipment_id"
    if permitted(req, "quotes"):
        q = inquiries.rows(req).filter(unanswered=True).exclude(state__in=inquiries.FINAL)
        yield "inquiries", "action", q, "number", None, "pk"
        q = quotes.rows(req).filter(
            status__in=OPEN, quote__state="approved", quote__valid_until__gte=today
        )
        yield "quotes", "waiting", q, "quote__number", "quote__valid_until", "pk"
    if permitted(req, "booking"):
        yield (
            "bookings",
            "action",
            reservations.rows(req).filter(state="change"),
            "reference",
            "ready_on",
            "pk",
        )
    if permitted(req, "service"):
        yield (
            "services",
            "action",
            services.rows(req).filter(state__in=services.RESPOND),
            "number",
            "due_on",
            "pk",
        )
    if permitted(req, "billing"):
        q = invoice_data.rows(req).filter(received_at=None).exclude(bill__state="void")
        yield "bills", "unread", q, "bill__reference", "bill__due_on", "pk"
        q = reconciliation.active(req).filter(status__in=("pending", "answered"), latest=None)
        yield "statements", "pending", q, "statement__number", None, "pk"


def queue(req, today):
    result = []
    for area, view, qs, ref, due, target in tasks(req, today):
        fields = [ref, target]
        if due:
            fields.append(due)
        nearest = list(
            qs.order_by(due or "updated_at", "pk")
            .values(*fields)
            .annotate(found=Window(Count("pk")))[:3]
        )
        if not nearest:
            continue
        lead = nearest[0]
        deadline = lead.get(due)
        result.append(
            dict(
                area=area,
                view=view,
                count=lead["found"],
                due=deadline,
                urgent=bool(deadline and deadline <= today),
                items=[dict(id=x[target], reference=x[ref], due=x.get(due)) for x in nearest],
            )
        )
    return sorted(result, key=lambda x: (not x["urgent"], str(x["due"] or "9999-12-31")))


def progress(req):
    qs = tracking.with_facts(req, tracking.published(req))
    totals = qs.aggregate(
        live=Count("pk", filter=tracking.VIEWS["live"]),
        attention=Count("pk", filter=tracking.VIEWS["attention"]),
    )
    recent = qs.filter(tracking.VIEWS["live"]).order_by("-updated_at", "-pk")[:5]
    return dict(**totals, shipments=[tracking.item(j) for j in recent])


def balances(req):
    # The same named bill can be re-published. Select only visible releases;
    # aggregate signed postings once per charge, not payments joined to credits.
    bills = invoice_data.rows(req).order_by().values("bill_id")
    entries = AccountEntry.objects.filter(
        workspace=req.workspace,
        charge__workspace=req.workspace,
        charge__direction="AR",
        charge__party=req.customer.name,
        charge__shipment__customer=req.customer,
        charge__bill_lines__bill_id__in=bills,
        charge__bill_lines__reserved=True,
    )
    totals = (
        entries.values("charge__currency").annotate(total=Sum("delta")).order_by("charge__currency")
    )
    return [
        dict(currency=r["charge__currency"], balance=formatted(r["total"], r["charge__currency"]))
        for r in totals
        if r["total"]
    ]


class Home(ClientEndpoint):
    @consistent_read
    def get(self, request):
        today = timezone.localdate()
        data = dict(today=today, queue=queue(request, today))
        if permitted(request, "track"):
            data["progress"] = progress(request)
        if permitted(request, "billing"):
            data["balances"] = balances(request)
            if permitted(request, "remit"):
                data["reviewing"] = ReceiptAdvice.objects.filter(
                    workspace=request.workspace, portal=request.portal, state="pending"
                ).count()
        return Response(data)

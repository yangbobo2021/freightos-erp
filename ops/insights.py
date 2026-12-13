# SPDX-FileCopyrightText: 2026 yangbobo2021
from collections import Counter
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Prefetch, Q, Sum
from django.db.models.functions import Coalesce, TruncDate
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from . import product
from .access import COMMERCIAL, LEADS, Scoped, positive_id, require
from .billing.models import FreightBill
from .checks import discrepancies
from .models import (
    Audit,
    Charge,
    Consol,
    Container,
    Customer,
    Document,
    Enquiry,
    Milestone,
    Payment,
    Quote,
    Role,
    Shipment,
    Stage,
    Task,
)
from .money import formatted, rounded
from .movement import CONTAINERS
from .offices import location_map
from .records import ReadRecords
from .transport import FINAL


class AuditSerializer(serializers.ModelSerializer):
    actor = serializers.CharField(source="user.username", default="system", read_only=True)

    class Meta:
        model = Audit
        exclude = ("workspace", "user")


class History(ReadRecords):
    queryset = Audit.objects.select_related("user")
    serializer_class = AuditSerializer
    filters = {"resource": "resource", "target": "target", "action": "action"}
    search_fields = ("label", "user__username", "action")

    def get_queryset(self):
        query = super().get_queryset()
        if not self.request.commercial and self.request.query_params.get("resource") in (
            "charge",
            "quote",
            "freightbill",
        ):
            require(self.request, COMMERCIAL)
        if self.request.member.role not in (*LEADS, Role.AUDITOR):
            if not self.request.query_params.get("target") or self.request.query_params.get(
                "resource"
            ) not in ("shipment", "charge", "quote", "document", "task", "consol", "freightbill"):
                require(self.request, LEADS)
            query = query.filter(
                resource=self.request.query_params["resource"],
                target=positive_id(self.request.query_params["target"]),
            )
        return query


def month_dates(day):
    first = day.replace(day=1)
    previous = (first - timedelta(days=1)).replace(day=1)
    return first, previous


def totals(workspace, start=None, end=None):
    charges = Charge.objects.filter(workspace=workspace).exclude(state="void")
    if start:
        charges = charges.filter(created_at__date__gte=start)
    if end:
        charges = charges.filter(created_at__date__lt=end)
    rows = {}
    zero = Decimal("0.00")
    for item in charges.values("currency", "direction", "state").annotate(total=Sum("amount")):
        fields = ("ar", "ap", "paid_ar", "paid_ap", "unpaid_ar", "unpaid_ap", "margin")
        row = rows.setdefault(item["currency"], dict.fromkeys(fields, zero))
        side = item["direction"].lower()
        row[side] += item["total"]
        row["margin"] = row["ar"] - row["ap"]
        if item["state"] in ("paid", "invoiced"):
            row["unpaid_" + side] += item["total"]
    payments = Payment.objects.filter(workspace=workspace, charge__in=charges, reversed_reason="")
    for item in payments.values("charge__currency", "charge__direction").annotate(
        total=Sum("amount")
    ):
        row = rows.get(item["charge__currency"])
        if row:
            side = item["charge__direction"].lower()
            row["paid_" + side] = item["total"]
            row["unpaid_" + side] -= item["total"]
    return {
        k: {name: formatted(rounded(value, 3), k) for name, value in entry.items()}
        for k, entry in sorted(rows.items())
    }


def attention(workspace, today, commercial):
    """Surface actionable exceptions using actual evidence, not model output."""

    def card(kind, priority, obj, due=None, **info):
        return {
            "kind": kind,
            "priority": priority,
            "id": obj.pk,
            "number": obj.number,
            "due": due,
            **info,
        }

    waiting = (
        Shipment.objects.filter(
            workspace=workspace,
            stage__in=[Stage.BOOKED, Stage.LOADED],
            consol__cutoff__lte=today + timedelta(days=2),
        )
        .exclude(direction="import")
        .select_related("consol")
    )
    for job in waiting.order_by("consol__cutoff", "id"):
        yield card(
            "cutoff",
            0 if job.consol.cutoff <= today else 1,
            job,
            job.consol.cutoff,
            customer=job.customer_name,
        )
    jobs = (
        Shipment.objects.filter(workspace=workspace, documents__archived_reason="")
        .exclude(stage__in=FINAL)
        .distinct()
    )
    for job in jobs.prefetch_related(
        Prefetch("documents", Document.objects.defer("data", "text"))
    ).order_by("-updated_at"):
        issues = discrepancies(job)
        if issues:
            yield card("mismatch", 0, job, issues=issues, customer=job.customer_name)
    if commercial:
        for charge in Charge.objects.filter(
            workspace=workspace, state="invoiced", due_on__lt=today
        ).order_by("due_on", "id"):
            yield card(
                "overdue",
                1,
                charge,
                charge.due_on,
                customer=charge.party,
                shipment=charge.shipment_id,
            )
    for job in (
        Shipment.objects.filter(workspace=workspace, stage=Stage.DEPARTED, consol__eta__lt=today)
        .select_related("consol")
        .order_by("consol__eta")
    ):
        yield card("eta", 1, job, job.consol.eta, customer=job.customer_name)
    tasks = product.tasks(
        workspace, Task.objects.filter(workspace=workspace, completed_at=None)
    ).order_by("due_on", "id")
    for obj in tasks:
        yield card(
            "task",
            1 if obj.priority == "high" or obj.due_on <= today else 2,
            obj,
            obj.due_on,
            title=obj.title,
            shipment=obj.shipment_id,
        )
    if commercial:
        for quote in Quote.objects.filter(workspace=workspace, state="draft").order_by(
            "valid_until"
        ):
            yield card(
                "approval", 2, quote, quote.valid_until, customer=quote.customer_snapshot["name"]
            )
    for mail in (
        Enquiry.objects.filter(workspace=workspace, state="new")
        .order_by("-id")
        .only("number", "subject")
    ):
        yield card("mail", 2, mail, title=mail.subject)


def alerts(workspace, day, commercial):
    return sorted(
        attention(workspace, day, commercial), key=lambda x: (x["priority"], x["due"] or day)
    )


def overview(workspace, commercial):
    today = timezone.localdate()
    month, last = month_dates(today)
    shipments = Shipment.objects.filter(workspace=workspace)
    current = shipments.exclude(stage__in=FINAL)
    sea = current.filter(stage=Stage.DEPARTED)
    lanes = (
        current.values("origin", "destination")
        .annotate(count=Count("id"), sea=Count("id", filter=Q(stage=Stage.DEPARTED)))
        .order_by("-sea", "-count", "origin")
    )
    sailings = list(lanes)
    tasks = product.tasks(workspace, Task.objects.filter(workspace=workspace, completed_at=None))
    issues = alerts(workspace, today, commercial)
    return {
        "first_job": None
        if workspace.training or shipments.exists()
        else {
            "customers": Customer.objects.filter(workspace=workspace, active=True).exists(),
            "inbox": Enquiry.objects.filter(workspace=workspace).exclude(state="archived").exists(),
            "quotes": commercial
            and Quote.objects.filter(workspace=workspace).exclude(state="void").exists(),
        },
        "date": today,
        "active": current.count(),
        "sea": sea.count(),
        "boxes": Container.objects.filter(
            workspace=workspace, shipment__stage=Stage.DEPARTED, returned=False
        ).count(),
        "tasks": tasks.count(),
        "due": tasks.filter(due_on__lte=today).count(),
        "departures": current.filter(
            consol__etd=today, stage__in=[Stage.BOOKED, Stage.LOADED, Stage.CLEARED]
        )
        .exclude(direction="import", stage=Stage.CLEARED)
        .count(),
        "routes": sailings,
        "new": shipments.filter(created_at__date__gte=month).count(),
        "mail": Enquiry.objects.filter(workspace=workspace, state="new").count(),
        "review": Document.objects.filter(
            workspace=workspace, archived_reason="", reviewed_by=None
        ).count(),
        "alerts": issues[:6],
        "attention": len(issues),
        "urgent": sum(x["priority"] == 0 for x in issues),
        "totals": totals(workspace, month) if commercial else {},
        "previous": totals(workspace, last, month) if commercial else {},
    }


class Overview(Scoped, APIView):
    def get(self, request):
        return Response(overview(request.workspace, request.commercial))


class Decisions(Scoped, APIView):
    def get(self, request):
        items = alerts(request.workspace, timezone.localdate(), request.commercial)
        if priority := request.query_params.get("priority"):
            items = [row for row in items if str(row["priority"]) == priority]
        page = serializers.IntegerField(min_value=1, max_value=1000000).run_validation(
            request.query_params.get("page", 1)
        )
        return Response({"results": items[30 * (page - 1) : 30 * page], "count": len(items)})


class Ports(Scoped, APIView):
    def get(self, request):
        return Response(location_map(request.workspace, request.commercial))


class Search(Scoped, APIView):
    def get(self, request):
        term = request.query_params.get("q", "").strip()[:100]
        if not term:
            return Response([])
        fields = {
            Shipment: (
                "shipments",
                "customer_name",
                "hbl",
                "booking",
                "containers__code",
                "consol__mbl",
                "reference",
                "origin",
                "destination",
            ),
            Customer: ("customers", "name", "contact", "email"),
            Quote: ("quotes", "customer__name", "carrier", "origin", "destination"),
            Consol: ("consols", "vessel", "voyage", "mbl", "carrier"),
            Enquiry: ("inbox", "subject", "sender"),
            Document: ("documents", "filename", "shipment__number"),
            Charge: ("charges", "party", "invoice", "item"),
            FreightBill: ("bills", "party", "reference"),
            Task: ("tasks", "title", "shipment__number"),
        }
        results = []
        for model, (kind, name, *more) in fields.items():
            if model in (Quote, Charge, FreightBill) and not request.commercial:
                continue
            criteria = Q(number__icontains=term)
            for key in (name, *more):
                criteria |= Q(**{key + "__icontains": term})
            matches = model.objects.filter(criteria, workspace=request.workspace)
            if model is Task:
                matches = product.tasks(request.workspace, matches)
            query = matches.values("id", "number", name).distinct().order_by("-id")[:6]
            results.extend(
                {"kind": kind, "id": row["id"], "number": row["number"], "label": row[name]}
                for row in query
            )
        return Response(results)


class Analytics(Scoped, APIView):
    commercial_only = True

    def get(self, request):
        workspace = request.workspace
        today = timezone.localdate()
        first, _ = month_dates(today)
        field = serializers.DateField()
        start = field.run_validation(request.query_params.get("start", first))
        end = field.run_validation(request.query_params.get("end", today))
        if end < start or (end - start).days > 365 or end.year >= 9999:
            raise serializers.ValidationError("请选择 1 至 366 天的日期范围。")
        jobs = Shipment.objects.filter(
            workspace=workspace, created_at__date__range=(start, end)
        ).exclude(stage=Stage.CANCELLED)
        new = {
            row["day"]: row["count"]
            for row in jobs.annotate(day=TruncDate("created_at"))
            .values("day")
            .annotate(count=Count("pk"))
        }
        departures = Counter(
            Milestone.objects.filter(
                workspace=workspace, occurred_on__range=(start, end), stage=Stage.DEPARTED
            ).values_list("occurred_on", flat=True)
        )
        days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
        revenue = Charge.objects.filter(
            workspace=workspace, created_at__date__range=(start, end), pass_through=False
        ).exclude(state="void")
        customers = (
            revenue.annotate(
                account_name=Coalesce("shipment__customer_name", "service_customer__name"),
                account_id=Coalesce("shipment__customer_id", "service_customer_id"),
            )
            .values("currency", "account_name", "account_id")
            .annotate(
                ar=Sum("amount", filter=Q(direction="AR"), default=Decimal("0")),
                ap=Sum("amount", filter=Q(direction="AP"), default=Decimal("0")),
            )
            .order_by("currency", "-ar")[:500]
        )
        return Response(
            {
                "start": start,
                "end": end,
                "totals": totals(workspace, start, end + timedelta(days=1)),
                "all": totals(workspace),
                "new": jobs.count(),
                "departed": sum(departures.values()),
                "trend": [
                    {"day": day, "new": new.get(day, 0), "departed": departures[day]}
                    for day in days
                ],
                "routes": jobs.values("origin", "destination")
                .annotate(
                    count=Count("id"),
                    boxes=Sum("quantity", filter=Q(equipment__in=CONTAINERS), default=0),
                )
                .order_by("-count", "origin")[:15],
                "customers": [
                    {
                        "shipment__customer_id": c["account_id"],
                        "shipment__customer_name": c["account_name"],
                        "currency": c["currency"],
                        **{k: formatted(rounded(c[k], 3), c["currency"]) for k in ("ar", "ap")},
                    }
                    for c in customers
                ],
            }
        )

# SPDX-FileCopyrightText: 2026 yangbobo2021
from collections import Counter
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from . import firstwork, product
from .access import COMMERCIAL, LEADS, Scoped, positive_id, require
from .air.timetable import plan_day
from .metrics.query import instant
from .models import (
    Audit,
    Charge,
    Container,
    Document,
    Enquiry,
    Milestone,
    Payment,
    Role,
    Shipment,
    Stage,
    Task,
)
from .money import formatted, totals_by
from .movement import CONTAINERS
from .offices import location_map
from .opening.dates import opened
from .records import ReadRecords
from .report_read import consistent_read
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

    def retrieve(self, request, *args, **kwargs):
        event = self.get_object()
        data = self.get_serializer(event).data
        if event.action in ("model_request", "model_result"):
            from .application.model_calls import describe

            if call := describe(event):
                data["model_call"] = call
        return Response(data)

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
    charges = (
        Charge.objects.filter(workspace=workspace)
        .exclude(state="void")
        .annotate(carried=Q(opening_balance__isnull=False))
    )
    if start or end:
        charges = charges.filter(carried=False)
    if start:
        charges = charges.filter(created_at__gte=instant(start))
    if end:
        charges = charges.filter(created_at__lt=instant(end))
    rows = {}
    zero = Decimal("0.00")
    for item in totals_by(charges, "amount", "currency", "direction", "state", "carried"):
        fields = ("ar", "ap", "paid_ar", "paid_ap", "unpaid_ar", "unpaid_ap", "margin")
        row = rows.setdefault(item["currency"], dict.fromkeys(fields, zero))
        side = item["direction"].lower()
        if not item["carried"]:
            row[side] += item["total"]
        row["margin"] = row["ar"] - row["ap"]
        if item["state"] in ("paid", "invoiced"):
            row["unpaid_" + side] += item["total"]
    payments = Payment.objects.filter(workspace=workspace, charge__in=charges, reversed_reason="")
    for item in totals_by(payments, "amount", "charge__currency", "charge__direction"):
        row = rows.get(item["charge__currency"])
        if row:
            side = item["charge__direction"].lower()
            row["paid_" + side] = item["total"]
            row["unpaid_" + side] -= item["total"]
    return {
        k: {name: formatted(value, k) for name, value in entry.items()}
        for k, entry in sorted(rows.items())
    }


@consistent_read
def overview(request, *, onboarding=False):
    from .agenda.queue import worklist
    from .sea.models import SeaUnit

    workspace = request.workspace
    commercial = request.commercial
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
    issues = worklist(request, {}, 6)
    # Shared and shipper-owned units may have no per-job Container row.
    boxes = (
        Container.objects.filter(
            workspace=workspace, shipment__stage=Stage.DEPARTED, returned=False
        )
        .order_by()
        .values_list("code", flat=True)
    )
    aboard = (
        SeaUnit.objects.filter(workspace=workspace, state="aboard")
        .exclude(booking__service="loose")
        .order_by()
        .values_list("code", flat=True)
    )
    return {
        "first_job": firstwork.facts(request)
        if onboarding and not workspace.training and not shipments.exists()
        else None,
        "date": today,
        "active": current.count(),
        "sea": sea.count(),
        "boxes": boxes.union(aboard).count(),
        "tasks": tasks.count(),
        "due": tasks.filter(Q(due_on__lte=today) | Q(target_at__date__lte=today)).count(),
        "departures": current.alias(effective_etd=plan_day("etd"))
        .filter(effective_etd=today, stage__in=[Stage.BOOKED, Stage.LOADED, Stage.CLEARED])
        .exclude(direction="import", stage=Stage.CLEARED)
        .count(),
        "routes": sailings,
        "new": shipments.annotate(opened=opened()).filter(opened__gte=month).count(),
        "mail": Enquiry.objects.filter(workspace=workspace, state="new").count(),
        "review": Document.objects.filter(
            workspace=workspace, archived_reason="", reviewed_by=None
        ).count(),
        "alerts": issues["results"],
        "attention": issues["count"],
        "urgent": issues["levels"].get(0, 0),
        "scopes": issues["scopes"],
        "windows": issues["windows"],
        "as_of": issues["as_of"],
        "totals": totals(workspace, month) if commercial else {},
        "previous": totals(workspace, last, month) if commercial else {},
    }


class Overview(Scoped, APIView):
    @consistent_read
    def get(self, request):
        return Response(overview(request, onboarding=True))


class Decisions(Scoped, APIView):
    @consistent_read
    def get(self, request):
        from .agenda.queue import worklist

        return Response(worklist(request, request.query_params))


class Ports(Scoped, APIView):
    def get(self, request):
        return Response(location_map(request.workspace, request.commercial))


class Analytics(Scoped, APIView):
    commercial_only = True

    @consistent_read
    def get(self, request):
        workspace = request.workspace
        today = timezone.localdate()
        first, _ = month_dates(today)
        field = serializers.DateField()
        start = field.run_validation(request.query_params.get("start", first))
        end = field.run_validation(request.query_params.get("end", today))
        if end < start or (end - start).days > 365 or end.year >= 9999:
            raise serializers.ValidationError("请选择 1 至 366 天的日期范围。")
        window = dict(
            created_at__gte=instant(start), created_at__lt=instant(end + timedelta(days=1))
        )
        jobs = (
            Shipment.objects.filter(workspace=workspace)
            .annotate(day=opened())
            .filter(day__range=(start, end))
            .exclude(stage=Stage.CANCELLED)
        )
        new = {row["day"]: row["count"] for row in jobs.values("day").annotate(count=Count("pk"))}
        departures = Counter(
            Milestone.objects.filter(
                workspace=workspace, occurred_on__range=(start, end), stage=Stage.DEPARTED
            ).values_list("occurred_on", flat=True)
        )
        days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
        revenue = Charge.objects.filter(
            workspace=workspace, pass_through=False, opening_balance__isnull=True, **window
        ).exclude(state="void")
        turnover = revenue.annotate(
            account_name=Coalesce("shipment__customer_name", "service_customer__name"),
            account_id=Coalesce("shipment__customer_id", "service_customer_id"),
        )
        accounts = {}
        for r in totals_by(
            turnover, "amount", "currency", "account_name", "account_id", "direction"
        ):
            key = (r["currency"], r["account_id"], r["account_name"])
            account = accounts.setdefault(
                key,
                dict(
                    currency=r["currency"],
                    account_id=r["account_id"],
                    account_name=r["account_name"],
                    ar=Decimal(0),
                    ap=Decimal(0),
                ),
            )
            account[r["direction"].lower()] = r["total"]
        customers = sorted(
            accounts.values(),
            key=lambda r: (r["currency"], -r["ar"], r["account_id"], r["account_name"]),
        )[:500]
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
                "routes": list(
                    jobs.values("origin", "destination")
                    .annotate(
                        count=Count("id"),
                        boxes=Sum("quantity", filter=Q(equipment__in=CONTAINERS), default=0),
                    )
                    .order_by("-count", "origin", "destination")[:15]
                ),
                "customers": [
                    {
                        "shipment__customer_id": c["account_id"],
                        "shipment__customer_name": c["account_name"],
                        "currency": c["currency"],
                        **{k: formatted(c[k], c["currency"]) for k in ("ar", "ap")},
                    }
                    for c in customers
                ],
            }
        )

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Live forwarding responsibilities and independent approvals in one office."""

from dataclasses import dataclass
from datetime import date

from django.db.models import Case, F, OuterRef, QuerySet, Subquery, When
from django.utils import timezone

from ..access import DESK, FINANCE, LEADS, OPERATIONS, SALES, STAFF
from ..air.common import PLANNING
from ..air.models import AirBooking, Hop
from ..billing.models import (
    BillCredit,
    CreditControl,
    FeeBasis,
    FreightBill,
    FundsOrder,
    PeriodReview,
)
from ..models import Rule, Shipment, Stage
from ..notices.models import CarrierNotice
from ..opening.models import OpeningBatch, OpeningReturn
from ..payables.models import SupplierCorrection
from ..rfq.models import RfqFile
from ..sales.models import OPEN, Opportunity, QuoteRelease
from ..sales.offers import monitoring
from .planner import queue


@dataclass(frozen=True)
class Register:
    kind: str
    group: str
    query: QuerySet
    link: str
    caption: str
    roles: tuple
    due: str = ""
    person: str = "owner"
    number: str = "number"
    target: str = "pk"
    related: tuple = ()

    def owned(self, member):
        return self.query.filter(**{self.person + "_id": member})

    def values(self, member, ids=None):
        q = self.owned(member)
        if ids is not None:
            q = q.filter(pk__in=ids)
        keys = ["pk", "version", self.caption, self.target, *self.related]
        if self.number:
            keys.append(self.number)
        if self.due:
            keys.append(self.due)
        return q.values(*dict.fromkeys(keys)).order_by("pk")

    def entry(self, row, person, reviewers, today):
        pk = row["pk"]
        due = row.get(self.due)
        number = row[self.number] if self.number else "#" + str(pk)
        route = self.link + str(row[self.target])
        if self.kind == "feecheck":
            route += "?tab=charges"
        date_due = timezone.localtime(due).date() if hasattr(due, "tzinfo") else due
        if self.kind == "queue" and row["target_at"]:
            date_due = timezone.localtime(row["target_at"]).date()
        eligible = person["active"] and person["role"] in self.roles
        needs = (
            reviewers.get(self.roles, set()) - {person["id"]} if self.group == "review" else None
        )
        return dict(
            kind=self.kind,
            id=pk,
            group=self.group,
            version=row["version"],
            number=number,
            label=row[self.caption] or "",
            to=route,
            due=date_due,
            late=bool(date_due and date_due < today),
            missing=(not eligible) if needs is None else not needs,
            reviewers=len(needs) if needs is not None else None,
            team=row.get("team_id"),
            related={k: row[k] for k in self.related},
        )


def registers(ws):
    """Never change authors of reviews or bypass a team's ownership rules."""
    flight = (
        Hop.objects.filter(booking_id=OuterRef("pk"), workspace=ws, active=True)
        .exclude(state="completed")
        .order_by("sequence")
        .annotate(
            planned=Case(
                When(state="departed", then=F("flight__arrive")),
                When(state="accepted", then=F("flight__depart")),
                When(state="planned", then=F("flight__cutoff")),
            )
        )
    )
    jobs = Shipment.objects.filter(workspace=ws).exclude(stage__in=Stage.terminal())
    tasks = queue(ws)
    simple = tasks.filter(team=None, managed=False)
    cases = Opportunity.objects.filter(workspace=ws, phase__in=OPEN)
    offers = QuoteRelease.objects.filter(monitoring(), workspace=ws, quote__workspace=ws)
    batches = OpeningBatch.objects.filter(workspace=ws, state="pending")
    bills = FreightBill.objects.filter(workspace=ws)
    return [
        Register(
            "job",
            "direct",
            jobs,
            "/shipments/",
            "customer_name",
            DESK,
            related=("mode", "direction", "stage", "hbl", "booking", "reference", "customer_id"),
        ),
        Register(
            "air",
            "direct",
            AirBooking.objects.filter(
                workspace=ws, state__in=("requested", "confirmed", "travelling"), file__workspace=ws
            ).annotate(target_on=Subquery(flight.values("planned")[:1])),
            "/work/air-bookings/",
            "request_ref",
            PLANNING,
            "target_on",
            related=("state", "confirmation", "file__version", "review"),
        ),
        *(
            Register(
                "notice-" + mode,
                "direct",
                CarrierNotice.objects.filter(workspace=ws, state="open", mode=mode).defer(
                    "data", "sections"
                ),
                "/carrier-notices/",
                "subject",
                roles,
                "due_on",
                related=("mode", "filename", "state"),
            )
            for mode, roles in (("air", PLANNING), ("ocean", OPERATIONS), ("pod", PLANNING))
        ),
        Register(
            "task",
            "direct",
            simple,
            "/tasks/",
            "title",
            STAFF,
            "due_on",
            related=("source", "priority", "shipment_id", "shipment__number", "shipment__version"),
        ),
        Register(
            "rule",
            "direct",
            Rule.objects.filter(workspace=ws, active=True, team=None),
            "/rules/",
            "title",
            STAFF,
            number="",
            related=("stage", "offset_days"),
        ),
        Register(
            "rfq",
            "direct",
            RfqFile.objects.filter(workspace=ws, enquiry__workspace=ws, enquiry__opportunity=None)
            .exclude(enquiry__state__in=("won", "archived"))
            .annotate(
                target_on=Case(When(contacted_at=None, then=F("reply_due")), default=F("price_due"))
            ),
            "/rfqs/",
            "enquiry__subject",
            SALES,
            "target_on",
            target="enquiry_id",
            number="enquiry__number",
            related=("enquiry__version", "enquiry__state", "price_due"),
        ),
        Register(
            "sale",
            "direct",
            cases.filter(customer__active=True, customer__workspace=ws),
            "/pipeline/",
            "title",
            SALES,
            "next_on",
            related=("customer__name", "phase", "next_step"),
        ),
        Register(
            "offer",
            "direct",
            offers,
            "/quotes/",
            "quote__customer__name",
            SALES,
            "follow_on",
            target="quote_id",
            number="quote__number",
            related=("quote__version", "status"),
        ),
        Register(
            "queue",
            "queue",
            tasks.exclude(team=None, managed=False),
            "/tasks/",
            "title",
            STAFF,
            "due_on",
            related=("team_id", "target_at", "work_link", "shipment__number"),
        ),
        Register(
            "customer",
            "source",
            cases.filter(customer__active=False),
            "/pipeline/",
            "title",
            SALES,
            "next_on",
        ),
        Register(
            "draft",
            "source",
            bills.filter(state__in=("draft", "returned")),
            "/bills/",
            "party",
            FINANCE,
            "due_on",
            "preparer",
            related=("reference", "state"),
        ),
        Register(
            "bill",
            "review",
            bills.filter(state="review"),
            "/bills/",
            "party",
            FINANCE,
            "due_on",
            "preparer",
            related=("reference",),
        ),
        Register(
            "adjustment",
            "review",
            BillCredit.objects.filter(workspace=ws, state="pending", supplier_note=None),
            "/bills/",
            "reference",
            FINANCE,
            person="prepared",
            target="bill_id",
        ),
        Register(
            "supplier",
            "review",
            SupplierCorrection.objects.filter(workspace=ws, state="pending"),
            "/payables/",
            "source__filename",
            FINANCE,
            person="actor",
            number="source__number",
            target="source_id",
        ),
        Register(
            "funds",
            "review",
            FundsOrder.objects.filter(workspace=ws, state="review"),
            "/funds/",
            "party",
            FINANCE,
            person="applicant",
        ),
        Register(
            "credit",
            "review",
            CreditControl.objects.filter(workspace=ws, state="review"),
            "/credit/",
            "customer_name",
            FINANCE,
            person="applicant",
        ),
        Register(
            "feecheck",
            "review",
            FeeBasis.objects.filter(workspace=ws, state="pending"),
            "/shipments/",
            "direction",
            FINANCE,
            person="applicant",
            target="shipment_id",
            related=("shipment__number",),
        ),
        Register(
            "period",
            "review",
            PeriodReview.objects.filter(workspace=ws, state="pending"),
            "/periods/",
            "operation",
            LEADS,
            person="applicant",
            related=("through",),
        ),
        Register(
            "cutover",
            "review",
            batches.filter(kind="shipments"),
            "/opening-shipments/",
            "system",
            LEADS,
            person="preparer",
            related=("cutoff",),
        ),
        Register(
            "balance",
            "review",
            batches.filter(kind="balances"),
            "/opening-balances/",
            "system",
            FINANCE,
            person="preparer",
            related=("cutoff",),
        ),
        Register(
            "return",
            "review",
            OpeningReturn.objects.filter(workspace=ws, state="pending"),
            "/opening-balances/",
            "line__invoice",
            FINANCE,
            person="preparer",
            target="line__batch_id",
        ),
    ]


def order(entry):
    return (
        not entry["missing"],
        entry["due"] or date.max,
        entry["number"],
        entry["kind"],
        entry["id"],
    )

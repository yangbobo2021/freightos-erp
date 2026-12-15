# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Find the source of a reference, using the same visibility as the destination."""

import re
from dataclasses import dataclass
from unicodedata import normalize

from django.db.models import Case, CharField, Q, Value, When
from django.db.models.functions import Cast
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from . import product
from .access import FINANCE, OPERATIONS, Scoped
from .billing.models import CreditControl, FreightBill, FundsOrder, StatementEdition
from .boards.base import BOARDS
from .boards.forms import pair
from .decisions.visibility import visible
from .models import (
    Charge,
    Consol,
    Container,
    Customer,
    Document,
    Enquiry,
    Quote,
    Rate,
    Remittance,
    Role,
    Shipment,
    Task,
)
from .opening.models import OpeningBatch
from .payables.models import SupplierPacket
from .sales.models import Opportunity
from .semantics.catalogue import BY_MODEL


@dataclass(frozen=True)
class Index:
    section: str
    kind: str
    title: str
    source: object
    label: str
    fields: str
    key: str = "number"
    reference: str = ""


DIRECT = (
    Index(
        "freight",
        "shipments",
        "单票|Shipment",
        Shipment,
        "customer_name",
        "hbl booking containers__code consol__mbl consol__vessel consol__voyage reference origin destination goods shipper consignee",
        reference="hbl",
    ),
    Index(
        "freight",
        "consols",
        "集运|Consolidation",
        Consol,
        "carrier",
        "vessel voyage mbl origin destination",
        reference="mbl",
    ),
    Index(
        "freight",
        "containers",
        "货柜|Container",
        Container,
        "shipment__number",
        "seal shipment__hbl",
        "code",
        "seal",
    ),
    Index(
        "records",
        "customers",
        "客户|Customer",
        Customer,
        "name",
        "contact email phone international directory_terms registration local_name",
    ),
    Index("records", "inbox", "委托|Enquiry", Enquiry, "subject", "sender customer__name"),
    Index(
        "records",
        "documents",
        "单证|Document",
        Document,
        "filename",
        "shipment__customer_name shipment__number",
        reference="shipment__number",
    ),
    Index(
        "records",
        "tasks",
        "任务|Task",
        Task,
        "title",
        "shipment__number",
        reference="shipment__number",
    ),
)
COMMERCIAL = (
    Index(
        "money",
        "bills",
        "账单|Bill",
        FreightBill,
        "party",
        "reference credits__number credits__reference lines__charge__shipment__number",
        reference="reference",
    ),
    Index(
        "money",
        "charges",
        "费用|Charge",
        Charge,
        "party",
        "invoice item shipment__number",
        reference="invoice",
    ),
    Index(
        "money",
        "remittances",
        "收付款|Remittance",
        Remittance,
        "party",
        "reference",
        reference="reference",
    ),
    Index("money", "statements", "对账单|Statement", StatementEdition, "party", ""),
    Index(
        "money",
        "credit",
        "信用审批|Credit review",
        CreditControl,
        "customer_name",
        "customer__name shipment__number",
    ),
    Index(
        "money",
        "quotes",
        "报价|Quote",
        Quote,
        "customer__name",
        "carrier origin destination",
        reference="carrier",
    ),
    Index(
        "money",
        "pipeline",
        "销售机会|Opportunity",
        Opportunity,
        "title",
        "customer__name enquiry__number shipment__number",
    ),
    Index("money", "rates", "运价|Rate", Rate, "carrier", "origin destination equipment"),
)
FINANCIAL = (
    Index(
        "money",
        "payables",
        "应付原件|Supplier source",
        SupplierPacket,
        "filename",
        "extracted__vendor extracted__reference extracted__original",
    ),
    Index("money", "funds", "资金申请|Funds request", FundsOrder, "party", "shipment__number"),
)
# Direct fields or forward foreign keys only. Returning a value from a many-side
# join would repeat results or show an unrelated sibling's reference.
CONTEXT = {
    "dispatch-notices": ("recipient__name", "shipment__number"),
    "broker-cases": ("shipment__number", "reference"),
    "carrier-orders": ("carrier", "tracking"),
    "air-files": ("consol__number", "waybill__code"),
    "air-bookings": ("file__number", "file__waybill__code"),
    "air-incidents": ("hop__booking__number", "hop__flight__code"),
    "flights": ("carrier", "code"),
    "air-units": ("flight__code", "code"),
    "waybills": ("carrier", "consol__number"),
    "ocean-bookings": ("consol__number", "carrier_ref"),
    "ocean-bills": ("booking__number", "reference"),
    "sea-units": ("booking__number", "code"),
}
TRAVEL = set(CONTEXT) | {"sea-claims", "hub-plans", "hub-runs", "hub-stations", "advance-reports"}
PRICING = {
    "container-fees",
    "time-tariffs",
    "allotments",
    "quotas",
    "draws",
    "hub-terms",
    "hub-clearing",
    "exchange-rates",
}


def catalogue(req):
    yield from DIRECT
    batches = OpeningBatch.objects.filter(workspace=req.workspace)
    if req.member.role in (*OPERATIONS, Role.AUDITOR):
        yield Index(
            "freight",
            "opening-shipments",
            "在办交接|Shipment cutover",
            batches.filter(kind="shipments"),
            "system",
            "source_name origins__external",
        )
    if req.member.role in (*FINANCE, Role.AUDITOR):
        yield Index(
            "money",
            "opening-balances",
            "期初往来|Opening balances",
            batches.filter(kind="balances"),
            "system",
            "source_name balances__external balances__invoice",
        )
    yield Index(
        "records",
        "studio",
        "行动方案|Action plan",
        visible(req),
        "title",
        "shipment__number enquiry__number task__number quote__number bill__number payout__number collection__number",
    )
    if req.commercial:
        yield from COMMERCIAL
        if req.member.role in (*FINANCE, Role.AUDITOR):
            yield from FINANCIAL
    for slug, board in BOARDS.items():
        if (
            slug not in product.BASE
            or req.member.role not in board.read
            or not product.permitted(req.workspace, board)
        ):
            continue
        key = "number" if hasattr(board.model, "number") else "code"
        desc, ref = CONTEXT.get(
            slug, (next((k for k in board.search if k != key and "__" not in k), key), "")
        )
        section = "freight" if slug in TRAVEL else "money" if slug in PRICING else "records"
        yield Index(
            section,
            "work/" + slug,
            board.noun or board.title,
            board(req).query(),
            desc,
            " ".join(board.search),
            key,
            ref,
        )


def spellings(raw):
    terms = [raw]
    normalized = normalize("NFKC", raw)
    if normalized != raw:
        terms.append(normalized)
    compact = re.sub(r"[\s‐‑–—-]", "", normalized)
    if re.fullmatch(r"[0-9]{11}", compact):
        terms.extend([compact[:3] + "-" + compact[3:], compact])
    elif re.fullmatch(r"[A-Za-z]{4}[0-9]{7}", compact):
        terms.append(compact)
    return list(dict.fromkeys(terms))


def choices(req, c, terms, start, size):
    # Rank before limiting each family, then load just that page of display
    # fields. The inner distinct removes duplicates from related references.
    query = (
        c.source.objects.filter(workspace=req.workspace) if isinstance(c.source, type) else c.source
    )
    if (subject := BY_MODEL.get(query.model)) and req.member.role not in subject.roles:
        query = query.none()
    if c.source is Task:
        query = product.tasks(req.workspace, query)
    predicate = Q()
    primary = Q()
    secondary = Q()
    for term in terms:
        for key in dict.fromkeys([c.key, c.label, *c.fields.split()]):
            predicate |= Q(**{key + "__icontains": term})
        primary |= Q(**{c.key + "__iexact": term})
        secondary |= Q(**{c.label + "__iexact": term})
        if c.reference:
            secondary |= Q(**{c.reference + "__iexact": term})
    rank = Case(When(primary, then=0), When(secondary, then=1), default=2)
    ids = (
        query.filter(predicate)
        .order_by(rank, "-pk")
        .values("pk")
        .distinct()[start : start + size + 1]
    )

    def text(key):
        return Cast(key, CharField()) if key else Value("", output_field=CharField())

    return (
        query.model.objects.filter(workspace=req.workspace, pk__in=ids)
        .order_by()
        .values_list(
            Value(c.kind, output_field=CharField()),
            "pk",
            text(c.key),
            text(c.label),
            text(c.reference),
            rank,
        )
    )


class Search(Scoped, APIView):
    def get(self, request):
        p = request.query_params
        q = serializers.CharField(max_length=100, allow_blank=True).run_validation(p.get("q", ""))
        if not q:
            return Response([])
        section = serializers.ChoiceField(
            choices=["", "freight", "records", "money"]
        ).run_validation(p.get("section", ""))
        kind = p.get("kind")
        page = serializers.IntegerField(min_value=1, max_value=1000000).run_validation(
            p.get("page", 1)
        )
        indexes = {
            c.kind: c
            for c in catalogue(request)
            if (not section or c.section == section) and (not kind or c.kind == kind)
        }
        if not indexes:
            return Response([])
        size = 24 if kind else 6
        forms = spellings(q)
        queries = [choices(request, c, forms, (page - 1) * size, size) for c in indexes.values()]
        rows = queries[0].union(*queries[1:], all=True) if len(queries) > 1 else queries[0]
        order = {k: n for n, k in enumerate(indexes)}
        buckets = {}
        for hit in sorted(rows, key=lambda r: (r[5], order[r[0]], -r[1])):
            buckets.setdefault(hit[0], []).append(hit)
        matches = []
        for family, hits in buckets.items():
            c = indexes[family]
            model = c.source if isinstance(c.source, type) else c.source.model
            source = BY_MODEL.get(model)
            for _, pk, number, label, reference, rank in hits[:size]:
                matches.append(
                    (
                        rank,
                        order[family],
                        dict(
                            kind=family,
                            id=pk,
                            number=number,
                            label=label or "",
                            reference=reference or "",
                            title=pair(source.title if source else c.title),
                            section=c.section,
                            path=f"/{source.route if source else family}/{pk}",
                            more=len(hits) > size,
                        ),
                    )
                )
        return Response([x[2] for x in sorted(matches, key=lambda x: x[:2])])

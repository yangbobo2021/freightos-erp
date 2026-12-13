# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Unposted charges grouped for a human to choose a statement boundary."""

from collections import defaultdict
from datetime import timedelta

from django.db.models import Count, Min, Q
from django.utils import timezone

from ..access import positive_id
from ..directory.references import address as snapshot_address
from ..models import Charge, Customer, Stage
from ..money import formatted
from ..records import Pagination


def candidates(req):
    p = req.query_params
    fees = (
        Charge.objects.filter(
            workspace=req.workspace,
            state="estimated",
            pass_through=False,
            shipment_id__isnull=False,
        )
        .exclude(shipment__stage__in=(Stage.CLOSED, Stage.CANCELLED))
        .exclude(bill_lines__reserved=True)
    )
    if pk := p.get("shipment"):
        fees = fees.filter(shipment_id=positive_id(pk))
    if pk := p.get("charge"):
        fees = fees.filter(id=positive_id(pk))
    if direction := p.get("direction"):
        fees = fees.filter(direction=direction)
    if search := p.get("q", "").strip()[:160]:
        fees = fees.filter(
            Q(party__icontains=search)
            | Q(number__icontains=search)
            | Q(item__icontains=search)
            | Q(shipment__number__icontains=search)
            | Q(shipment__hbl__icontains=search)
            | Q(shipment__reference__icontains=search)
        )
    groups = (
        fees.values("direction", "currency", "party")
        .annotate(
            oldest=Min("created_at"), count=Count("pk"), jobs=Count("shipment_id", distinct=True)
        )
        .order_by("oldest", "party", "direction", "currency")
    )
    pager = Pagination()
    portion = pager.paginate_queryset(groups, req)
    if portion:
        clients = {
            c.name: c
            for c in Customer.objects.filter(
                workspace=req.workspace, name__in=[r["party"] for r in portion], active=True
            )
        }
        match = Q()
        for r in portion:
            match |= Q(**{k: r[k] for k in ("direction", "currency", "party")})
        values = defaultdict(int)
        sources = defaultdict(set)
        for d, c, party, v, sources_used in (
            fees.filter(match)
            .values_list("direction", "currency", "party", "amount", "directory")
            .iterator()
        ):
            values[d, party, c] += v
            if chosen := sources_used.get("party"):
                sources[d, party, c].add(
                    (chosen["id"], snapshot_address(chosen), chosen["terms_days"])
                )
        for r in portion:
            customer = clients.get(r["party"]) if r["direction"] == "AR" else None
            terms = customer.terms_days if customer else None
            address = customer.address if customer else ""
            choices = sources[r["direction"], r["party"], r["currency"]]
            if len(choices) == 1:
                _, address, terms = next(iter(choices))
                if r["direction"] == "AP":
                    terms = None
                if len(address) > 400:
                    address = ""
            elif len(choices) > 1:
                address, terms = "", None
            r.update(
                multiple_profiles=len(choices) > 1,
                amount=formatted(values[r["direction"], r["party"], r["currency"]], r["currency"]),
                address=address,
                terms=terms,
                due_on=timezone.localdate() + timedelta(days=terms) if terms is not None else None,
            )
    return pager.get_paginated_response(portion)

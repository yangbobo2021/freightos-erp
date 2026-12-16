# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Rebuild the authorized set of sources for one shipment, without fuzzy number joins."""

from collections import Counter, defaultdict
from dataclasses import dataclass

from django.db.models import BinaryField, CharField, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Cast
from rest_framework.exceptions import NotFound

from ..access import Conflict
from ..facts.models import FactRevision, Original
from ..foundation.fingerprints import digest
from ..models import Quote
from ..money import formatted
from .history import permitted

PAGE = 36


@dataclass(frozen=True)
class Link:
    section: str
    kind: str
    where: Q
    caption: str
    detail: str = ""
    scope: str = "job"


def links(req, job):
    j = job.pk
    here = Q(shipment_id=j)
    yield Link("source", "shipments", Q(pk=j), "number", "hbl")
    if job.quote_id:
        q = Q(pk=job.quote_id)
        # Resolve upstream IDs in the same office. A number found in text is not a link.
        source = (
            Quote.objects.filter(q, workspace=req.workspace).values("enquiry_id", "rate_id").first()
        )
        if source:
            if mail := source["enquiry_id"]:
                yield Link("source", "inbox", Q(pk=mail), "number", "subject")
                yield Link("source", "attachments", Q(enquiry_id=mail), "filename", "kind")
                yield Link("source", "replies", Q(enquiry_id=mail), "subject", "sender")
                yield Link("source", "rfq-files", Q(enquiry_id=mail), "id", "next_step")
                yield Link("source", "rfq-events", Q(enquiry_id=mail), "kind", "evidence")
                yield Link("pricing", "rfq-bids", Q(enquiry_id=mail), "number", "supplier")
                yield Link(
                    "pricing", "rfq-documents", Q(bid__enquiry_id=mail), "filename", "checksum"
                )
                yield Link("pricing", "rfq-selections", Q(quote_id=job.quote_id), "bid", "reason")
            if source["rate_id"]:
                yield Link(
                    "pricing", "rates", Q(pk=source["rate_id"]), "number", "carrier", "reference"
                )
            yield Link("pricing", "quotes", q, "number", "carrier")
    plans = here | Q(quote__shipment=j)
    if job.quote_id:
        plans |= Q(enquiry__quotes__shipment=j)
    plans |= Q(bill__lines__charge__shipment=j)
    yield Link("pricing", "briefs", plans, "number", "title", "reference")
    yield Link("documents", "documents", here, "number", "filename")
    yield Link("documents", "cargo", here, "goods", "sku")
    if job.consol_id:
        yield Link("freight", "consols", Q(pk=job.consol_id), "number", "mbl", "master")
    yield Link("freight", "legs", here, "reference", "carrier")
    yield Link("freight", "containers", here, "code", "seal")
    if job.mode == "air":
        yield from air(j)
    if job.mode in ("ocean", "river", "multimodal"):
        yield from ocean(j)
    yield Link("transit", "milestones", here, "stage", "occurred_on")
    yield Link("transit", "tasks", here, "number", "title")
    yield Link("delivery", "carrier-orders", here, "number", "tracking")
    yield Link("delivery", "carrier-events", Q(order__shipment=j), "action", "receipt")
    yield Link("delivery", "signed-receipts", Q(event__order__shipment=j), "row")
    notices = Q(proofs__event__order__shipment=j) | Q(calls__event__booking__parts__shipment=j)
    if job.consol_id:
        notices |= Q(actions__consol_id=job.consol_id)
    if job.mode == "air":
        notices |= Q(actions__flight__hops__booking__loads__house__shipment=j)
    yield Link("delivery", "carrier-notices", notices, "number", "subject", "reference")
    fee = Q(charge__shipment=j)
    bill = Q(bill__lines__charge__shipment=j)
    yield Link("accounting", "charges", here, "number", "item")
    yield Link("accounting", "bill-lines", fee, "item", "reason")
    yield Link(
        "accounting", "bills", Q(lines__charge__shipment=j), "number", "reference", "document"
    )
    yield Link("accounting", "credits", bill, "number", "reason", "document")
    yield Link("accounting", "matches", bill, "method", "evidence", "document")
    yield Link(
        "accounting",
        "payables",
        Q(results__bill__lines__charge__shipment=j),
        "number",
        "filename",
        "document",
    )
    yield Link(
        "accounting",
        "supplier-mails",
        Q(supplierpacket__results__bill__lines__charge__shipment=j),
        "filename",
        "",
        "document",
    )
    yield Link("cash", "funds", here | Q(lines__charge__shipment=j), "number", "party", "document")
    yield Link(
        "cash", "remittances", Q(allocations__charge__shipment=j), "number", "reference", "document"
    )
    yield Link(
        "cash",
        "receipts",
        Q(remittance__allocations__charge__shipment=j),
        "number",
        "reference",
        "document",
    )
    yield Link("cash", "payments", fee, "reference", "reversed_reason")
    yield Link("cash", "postings", fee, "event", "reference")
    yield Link("review", "job-effort", here, "process", "worked_on")
    yield Link(
        "review",
        "assessments",
        Q(plan__shipment=j) | Q(plan__quote__shipment=j) | Q(plan__bill__lines__charge__shipment=j),
        "verdict",
        "comment",
    )


def air(j):
    booking = Q(booking__loads__house__shipment=j)
    yield Link("freight", "air-files", Q(houses__shipment=j), "number", "", "master")
    yield Link("freight", "air-houses", Q(shipment_id=j), "label", "receipt")
    yield Link("freight", "air-advice", booking, "kind", "checksum", "master")
    yield Link(
        "freight", "air-bookings", Q(loads__house__shipment=j), "number", "confirmation", "master"
    )
    yield Link("freight", "air-loads", Q(house__shipment=j), "pieces")
    yield Link(
        "freight", "air-units", Q(packing__load__house__shipment=j), "code", "seal", "master"
    )
    yield Link("freight", "air-packing", Q(load__house__shipment=j), "receipt", "pieces")
    yield Link("transit", "air-sectors", booking, "sequence", "resolution", "master")
    yield Link(
        "transit",
        "flights",
        Q(hops__booking__loads__house__shipment=j),
        "code",
        "carrier",
        "master",
    )
    yield Link("transit", "air-incidents", Q(house__shipment=j), "number", "resolution")


def ocean(j):
    booking = Q(booking__parts__shipment=j)
    yield Link("freight", "ocean-bookings", Q(parts__shipment=j), "number", "carrier_ref", "master")
    yield Link("freight", "sea-requests", booking, "reference", "response", "master")
    yield Link("freight", "ocean-advice", booking, "confirmation", "checksum", "master")
    yield Link("freight", "sea-parts", Q(shipment_id=j), "party_ref", "previous_ref")
    yield Link("freight", "sea-units", Q(contents__part__shipment=j), "code", "seal", "master")
    yield Link(
        "freight", "gross-mass", Q(unit__contents__part__shipment=j), "kg", "provider", "master"
    )
    yield Link("freight", "stuffing", Q(part__shipment=j), "receipt", "discharge")
    yield Link(
        "documents",
        "ocean-bills",
        Q(part__shipment=j) | Q(part=None, booking__parts__shipment=j),
        "number",
        "reference",
        "bill",
    )
    yield Link("transit", "voyages", booking, "voyage", "port", "master")
    yield Link(
        "transit", "sea-events", Q(unit__contents__part__shipment=j), "stage", "station", "master"
    )
    yield Link("transit", "sea-claims", Q(item__part__shipment=j), "number", "outcome")


def custody(req, source):
    if not any(isinstance(f, BinaryField) for f in source.model._meta.concrete_fields):
        return Value(0)
    originals = (
        Original.objects.filter(
            workspace=req.workspace, resource=source.resource, target=OuterRef("pk")
        )
        .order_by()
        .values("target")
        .annotate(revisions=Sum("version"))
    )
    return Subquery(originals.values("revisions"))


def indexed(req, job):
    catalog = {}
    queries = []
    for link in links(req, job):
        try:
            source = permitted(req, link.kind)
        except NotFound:
            continue
        catalog[link.kind] = (link, source.resource)

        def display(key, cols=source.columns):
            # Never widen the permitted projection, even for an abbreviated title.
            if key in cols:
                return Cast(key, CharField())
            return Value("", output_field=CharField())

        # Only show the amount for an individual job entry. Editions retain
        # the original bill currency even if the live charge is revised later.
        parent = {"payments": "charge", "bill-lines": "bill"}.get(link.kind)
        amount = display("amount" if parent or link.kind == "charges" else "")
        currency = display("currency" if link.kind == "charges" else "")
        direction = display("direction" if link.kind == "charges" else "")
        if parent and parent in source.columns:
            currency = Cast(f"{parent}__currency", CharField())
            direction = Cast(f"{parent}__direction", CharField())

        queries.append(
            source.qs.filter(link.where)
            .order_by()
            .annotate(
                _kind=Value(link.kind, output_field=CharField()),
                _caption=display(link.caption),
                _detail=display(link.detail),
                _status=display("state" if "state" in source.columns else "stage"),
                _part=display("part" if link.scope == "bill" else ""),
                _amount=amount,
                _currency=currency,
                _direction=direction,
                _custody=custody(req, source),
            )
            .values_list(
                "pk",
                "version",
                "_kind",
                "_caption",
                "_detail",
                "_status",
                "_part",
                "_amount",
                "_currency",
                "_direction",
                "_custody",
            )
            .distinct()
        )
    # One SQL statement even for large consolidations. No queries per piece, fee or event.
    order = {kind: i for i, kind in enumerate(catalog)}
    selected = sorted(queries[0].union(*queries[1:], all=True), key=lambda v: (order[v[2]], v[0]))
    return catalog, selected


def details(req, records, catalog):
    if not records:
        return []
    targets = defaultdict(list)
    for pk, _, kind, *_ in records:
        targets[catalog[kind][1]].append(pk)
    match = Q()
    for resource, ids in targets.items():
        match |= Q(resource=resource, target__in=ids)
    history = FactRevision.objects.filter(workspace=req.workspace)
    latest = history.filter(resource=OuterRef("resource"), target=OuterRef("target")).order_by(
        "-ordinal"
    )
    heads = {
        (r.resource, r.target): r
        for r in history.filter(match, pk=Subquery(latest.values("pk")[:1]))
        .only("resource", "target", "ordinal", "operation__username", "operation__happened_at")
        .select_related("operation")
    }
    counts = Counter()
    disposed = Counter()
    for resource, pk, at in Original.objects.filter(match, workspace=req.workspace).values_list(
        "resource", "target", "disposed_at"
    ):
        counts[resource, pk] += 1
        if at:
            disposed[resource, pk] += 1
    results = []
    for pk, version, kind, title, detail, state, part, amount, currency, direction, _ in records:
        link, resource = catalog[kind]
        key = (resource, pk)
        head = heads.get(key)
        scope = link.scope
        if scope == "bill":
            scope = "job" if part else "master"
        results.append(
            dict(
                section=link.section,
                kind=kind,
                id=pk,
                version=version,
                caption=title or "",
                detail=detail or "",
                state=state or "",
                scope=scope,
                amount=formatted(amount, currency) if amount and currency else None,
                currency=currency or None,
                direction=direction or None,
                files=counts[key],
                disposed=disposed[key],
                revision=head.ordinal if head else None,
                actor=head.operation.username if head else None,
                at=head.operation.happened_at if head else None,
            )
        )
    return results


def chain(req, pk, *, page, section="", stamp="", focus="", files=False):
    job = permitted(req, "shipments").get(pk)
    catalog, index = indexed(req, job)
    # Include actor and current grant so continuation after reassignment requires a refresh.
    current = digest(
        [req.workspace.pk, req.member.pk, req.member.role, req.member.version, pk, index]
    )
    if (stamp or page > 1) and stamp != current:
        raise Conflict("业务或可见范围已变化，请刷新凭据清单。")
    # File disposition changes the cursor too. Disposed originals remain
    # discoverable with their disposition, never as downloadable copies.
    document_count = sum(bool(r[-1]) for r in index)
    visible = [r for r in index if r[-1]] if files else index
    totals = Counter(catalog[key][0].section for _, _, key, *_ in visible)
    if section and section not in totals:
        raise NotFound()
    take = [r for r in visible if not section or catalog[r[2]][0].section == section]
    if focus:
        # Resume by verified identity instead of trusting a page from another device.
        pos = next((i for i, r in enumerate(take) if f"{r[2]}.{r[0]}" == focus), None)
        if pos is None:
            raise NotFound()
        page = pos // PAGE + 1
    start = (page - 1) * PAGE
    return dict(
        shipment=job.pk,
        number=job.number,
        version=job.version,
        stamp=current,
        sections=totals,
        total=len(index),
        with_files=document_count,
        count=len(take),
        page=page,
        limit=PAGE,
        results=details(req, take[start : start + PAGE], catalog),
    )

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Scope private supplier terms to a checked request and reuse the freight rating kernel."""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from .. import pricing
from ..access import Conflict
from ..models import Quote
from ..money import formatted, unit_text

CARGO = (
    "mode",
    "direction",
    "origin",
    "destination",
    "category",
    "equipment",
    "quantity",
    "goods",
    "packages",
    "weight",
    "volume",
    "ready_on",
    "deliver_by",
    "incoterm",
)


def requirement(item):
    return {
        "customer": item.customer_id,
        **{k: item.fields[k] for k in CARGO if item.fields.get(k)},
    }


def matches(bid, item):
    return bid.edition == item.edition and item.reviewed_by_id and bid.cargo == requirement(item)


def window(bid, today):
    terms = bid.terms
    ready = bid.cargo.get("ready_on")
    start = max(today, date.fromisoformat(ready)) if ready else today
    if (date.max - start).days < terms["transit_days"]:
        return None, "unavailable"
    arrival = start + timedelta(days=terms["transit_days"])
    if terms["valid_until"] < start.isoformat():
        return arrival, "expired"
    if (due := bid.cargo.get("deliver_by")) and arrival.isoformat() > due:
        return arrival, "late"
    return arrival, None


def unavailable(bid, item, today):
    if not matches(bid, item):
        return "superseded"
    if bid.status != "priced":
        return bid.status
    if not item.customer.active:
        return "inactive"
    return window(bid, today)[1]


def amount(bid):
    c, t = bid.cargo, bid.terms
    fields = {k: c[k] for k in ("mode", "category", "equipment")}
    q = Quote(
        **fields,
        quantity=int(c["quantity"]),
        currency=t["currency"],
        carrier=t["carrier"],
        basis=t["rate_basis"],
        increment=Decimal(t["increment"]),
        divisor=t["divisor"],
        buy=Decimal(t["buy"]),
        minimum_buy=Decimal(t["minimum_buy"]),
        sell=Decimal(t["buy"]),
        surcharges=t["extras"],
        weight=Decimal(c["weight"]) if c.get("weight") else None,
        volume=Decimal(c["volume"]) if c.get("volume") else None,
    )
    lines = list(pricing.entries(q))
    cost = sum(line["buy"] for line in lines)
    return dict(total=str(cost), base=str(lines[0]["buy"]), units=str(lines[0]["units"]))


def cohort(service, currency):
    return service.strip().casefold(), currency


def tradeoffs(rows):
    """Show the earliest low-cost option and the least costly earliest arrival."""
    groups = defaultdict(list)
    for r in rows:
        if r["tags"] and not r["block"]:
            groups[cohort(r["service"], r["terms"]["currency"])].append(r)

    def cost(r):
        return Decimal(r["terms"]["total"])

    for (_, currency), group in groups.items():
        low = min(group, key=lambda r: (cost(r), r["arrival"]))
        fast = min(group, key=lambda r: (r["arrival"], cost(r)))
        yield dict(
            service=low["service"],
            low=low,
            fast=fast,
            ties=sum(len(r["tags"]) == 2 for r in group),
            premium=currency + " " + formatted(cost(fast) - cost(low), currency),
            days=(low["arrival"] - fast["arrival"]).days,
        )


def compare(item, now, active):
    rows = []
    groups = defaultdict(list)
    today = timezone.localdate(now)
    docs = defaultdict(list)
    uses = defaultdict(list)
    for d in item.bid_files:
        docs[d.bid_id].append(dict(id=d.pk, filename=d.filename, checksum=d.checksum))
    for q in item.alternatives:
        if use := getattr(q, "selection", None):
            uses[use.bid_id].append(dict(id=q.pk, number=q.number, state=q.state))
    for bid in item.orders:
        terms = bid.terms
        block = unavailable(bid, item, today)
        if not active:
            block = "closed"
        row = dict(
            id=bid.pk,
            number=bid.number,
            version=bid.version,
            edition=bid.edition,
            supplier=bid.supplier,
            service=bid.service,
            status=bid.status,
            channel=bid.channel,
            asked=bid.created_at,
            due_at=bid.due_at,
            request_proof=bid.request_proof,
            response_proof=bid.response_proof,
            responded_at=bid.responded_at,
            withdrawn=bid.withdrawn,
            terms=terms,
            block=block,
            documents=docs[bid.pk],
            used=uses[bid.pk],
            tags=[],
            comparable=0,
        )
        if terms:
            row["arrival"] = window(bid, today)[0]
            if not block:
                groups[cohort(bid.service, terms["currency"])].append(row)
        rows.append(row)
    for choices in groups.values():
        cheapest = min(Decimal(r["terms"]["total"]) for r in choices)
        fastest = min(r["arrival"] for r in choices)
        for r in choices:
            r["comparable"] = len(choices)
            if len(choices) > 1:
                if Decimal(r["terms"]["total"]) == cheapest:
                    r["tags"].append("cost")
                if r["arrival"] == fastest:
                    r["tags"].append("speed")
    return rows


def snapshot(q):
    # Sales prices may be revised. The selected cost and freight basis stay traceable.
    return dict(
        lane=[q.mode, q.direction, q.origin, q.destination, q.category, q.equipment],
        customer=q.customer_id,
        quantity=q.quantity,
        goods=q.goods,
        ready_on=str(q.ready_on or ""),
        estimated_on=str(q.estimated_on or ""),
        weight=str(q.weight.normalize()) if q.weight is not None else None,
        volume=str(q.volume.normalize()) if q.volume is not None else None,
        carrier=q.carrier,
        basis=q.basis,
        currency=q.currency,
        buy=unit_text(q.buy),
        minimum=unit_text(q.minimum_buy),
        increment=unit_text(q.increment),
        divisor=q.divisor,
        extras=[
            {k: line[k] for k in ("item", "party", "buy", "basis", "currency")}
            for line in q.surcharges
            if Decimal(line["buy"])
        ],
        total=pricing.totals(q)[q.currency]["buy"],
    )


def confirm(q):
    choice = getattr(q, "selection", None)
    if not choice:
        return
    bid = choice.bid
    today = timezone.localdate()
    if (
        q.enquiry_id != bid.enquiry_id
        or bid.workspace_id != q.workspace_id
        or unavailable(bid, q.enquiry, today)
        or q.valid_until.isoformat() > bid.terms["valid_until"]
        or q.estimated_on is None
        or q.estimated_on < window(bid, today)[0]
        or q.breaks
        or q.rate_id
        or snapshot(q) != choice.procurement
    ):
        raise Conflict("回价依据、成本或可用时效已改变，请重新核价。")


def payable(q, party, directory):
    choice = getattr(q, "selection", None)
    if not choice:
        return party, directory
    bid = choice.bid
    return bid.supplier, ({"party": bid.party} if bid.party else {})

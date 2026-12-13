# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read the residual balances shared by collections, cash projections and the desk."""

from datetime import date
from decimal import Decimal
from itertools import groupby
from operator import itemgetter
from typing import NamedTuple

from django.db.models import FilteredRelation, Q

from ..charge_sources import ADDITIONAL, origin, with_sources
from ..ledger import received
from ..models import Charge
from ..product import tracked

ZERO = Decimal(0)


class CurrentBill(NamedTuple):
    pk: int
    version: int
    number: str
    state: str


class OpenCharge(NamedTuple):
    pk: int
    version: int
    number: str
    item: str
    due_on: date
    party: str
    currency: str
    invoice: str
    shipment_id: int | None
    job: str
    direction: str
    amount: Decimal
    bill: CurrentBill | None


def operational_items(ws, query):
    """Retain source-specific rules for current or previous operating extensions."""
    for c in with_sources(query, ws).prefetch_related("payments").iterator(chunk_size=300):
        link = origin(c) or {}
        line = next(iter(c.current_bill), None)
        bill = (
            CurrentBill(line.bill_id, line.bill.version, line.bill.number, line.bill.state)
            if line
            else None
        )
        item = OpenCharge(
            c.pk,
            c.version,
            c.number,
            c.item,
            c.due_on,
            c.party,
            c.currency,
            c.invoice,
            c.shipment_id,
            c.shipment.number if c.shipment_id else "",
            c.direction,
            c.amount,
            bill,
        )
        yield item, c.amount - received(c), bool(link.get("held"))


def freight_items(query):
    # BillLine has at most one live reservation and DwellShare is one-to-one.
    # Only valid payments can repeat a row. Sum those in Decimal, as SQLite
    # SUM over a numeric column does not guarantee exact monetary arithmetic.
    rows = query.annotate(
        live_line=FilteredRelation("bill_lines", condition=Q(bill_lines__reserved=True)),
        paid=FilteredRelation("payments", condition=Q(payments__reversed_reason="")),
    ).values_list(
        "pk",
        "version",
        "number",
        "item",
        "due_on",
        "party",
        "currency",
        "invoice",
        "shipment_id",
        "shipment__number",
        "direction",
        "amount",
        "live_line__bill_id",
        "live_line__bill__version",
        "live_line__bill__number",
        "live_line__bill__state",
        "dwell_share__assessment__state",
        "paid__amount",
    )
    for _, group in groupby(rows.iterator(chunk_size=1500), key=itemgetter(0)):
        (
            pk,
            version,
            number,
            name,
            due,
            party,
            currency,
            invoice,
            shipment,
            job,
            direction,
            amount,
            bill_id,
            bill_version,
            bill_number,
            state,
            dwell,
            payment,
        ) = next(group)
        bill = CurrentBill(bill_id, bill_version, bill_number, state) if bill_id else None
        item = OpenCharge(
            pk,
            version,
            number,
            name,
            due,
            party,
            currency,
            invoice,
            shipment,
            job or "",
            direction,
            amount,
            bill,
        )
        received_total = sum((row[-1] or ZERO for row in group), payment or ZERO)
        # In the forwarding scope only reserved bills and disputed port
        # charges can suspend allocation. A current bill takes precedence.
        held = state != "issued" if bill else dwell == "disputed"
        yield item, amount - received_total, held


def open_items(ws, side="AR", **scope):
    query = Charge.objects.filter(
        workspace=ws,
        direction=side,
        state="invoiced",
        **scope,
    ).order_by("due_on", "pk")
    if any(tracked(ws, key) for key in ADDITIONAL):
        return operational_items(ws, query)
    return freight_items(query)

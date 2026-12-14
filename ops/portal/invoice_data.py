# SPDX-FileCopyrightText: 2026 yangbobo2021
"""The customer copy and the running account have separate lifetimes."""

from decimal import Decimal

from django.db.models import F, Prefetch
from django.utils import timezone

from ..access import Conflict
from ..billing.models import AccountEntry, BillCredit, BillLine
from ..billing.snapshot import line_data, totals
from ..money import formatted
from ..sales.presentation import checksum
from . import finance
from .models import BillDelivery


def take(values, *fields):
    return {k: values[k] for k in fields}


def customer(b):
    if b.direction != "AR" or not b.approved_at or not b.current_lines:
        return None
    jobs = [row.charge.shipment for row in b.current_lines]
    if not jobs[0].customer_id or any(
        j.workspace_id != b.workspace_id or j.customer_id != jobs[0].customer_id for j in jobs
    ):
        return None
    company = jobs[0].customer
    if company.workspace_id == b.workspace_id and company.name == b.party:
        return company


def copy(b):
    lines = [line_data(r, b.currency, actual=False) for r in b.current_lines]
    amounts = totals(lines, b.currency)
    return dict(
        number=b.number,
        edition=b.edition,
        reference=b.reference,
        party=b.party,
        currency=b.currency,
        issue_on=str(b.issue_on),
        due_on=str(b.due_on),
        office=take(b.office, "name", "tax_id", "address", "country"),
        address=b.address,
        tax_id=b.tax_id,
        memo=b.memo,
        **take(amounts, "amount", "tax", "net", "items", "jobs"),
        lines=[
            dict(
                **take(r, "sequence", "item", "amount", "tax", "net", "note"),
                shipment=take(
                    r["shipment"], "number", "house", "reference", "origin", "destination"
                ),
            )
            for r in lines
        ],
    )


def rows(req):
    lines = (
        BillLine.objects.filter(edition=F("bill__edition"))
        .select_related("charge", "charge__shipment")
        .prefetch_related("charge__payments")
    )
    return (
        BillDelivery.objects.filter(
            workspace=req.workspace,
            portal=req.portal,
            hidden_at=None,
            bill__workspace=req.workspace,
            bill__party=req.customer.name,
            bill__direction="AR",
            bill__approved_at__isnull=False,
        )
        .select_related("bill")
        .prefetch_related(Prefetch("bill__lines", lines, to_attr="current_lines"))
        .order_by("bill__due_on", "-pk")
    )


def current(item, company):
    # A stale projection must never redirect the release to a different account.
    b = item.bill
    if not b.current_lines or any(
        r.charge.shipment.customer_id != company.pk or r.charge.workspace_id != company.workspace_id
        for r in b.current_lines
    ):
        raise Conflict("请联系货代复核账单所属客户。")
    original = finance.original(item)
    if original != copy(b):
        raise Conflict("账单抬头或费用已变化，请联系货代。")
    return original


def summary(item, company):
    b = item.bill
    original = current(item, company)
    lines = [line_data(r, b.currency) for r in b.current_lines]
    total = totals(lines, b.currency)
    token = checksum(
        [
            item.digest,
            item.version,
            b.version,
            [[x["version"], x["current"], x["paid"], x["balance"]] for x in lines],
        ]
    )
    return dict(
        id=item.pk,
        version=b.version,
        token=token,
        state=b.state,
        received=item.received_at,
        at=item.created_at,
        late=b.due_on < timezone.localdate() and Decimal(total["balance"]) > 0,
        **take(
            original,
            "number",
            "reference",
            "currency",
            "amount",
            "issue_on",
            "due_on",
            "items",
            "jobs",
        ),
        **take(total, "paid", "credit", "current", "balance"),
    )


def details(item, company):
    b = item.bill
    data = summary(item, company)
    lines = {r.charge_id: r for r in b.current_lines}
    events = []
    for e in (
        AccountEntry.objects.filter(
            workspace=b.workspace_id, charge_id__in=lines, event__in=("payment", "reversal")
        )
        .order_by("effective_on", "pk")
        .values(
            "charge_id",
            "effective_on",
            "delta",
            "event",
            "payment__remittance__funds_move__kind",
            "payment__bank_share__bank_amount",
        )
    ):
        kind = e["event"]
        if e["payment__bank_share__bank_amount"] is not None:
            kind = "fx_payment" if kind == "payment" else "fx_reversal"
        elif e["payment__remittance__funds_move__kind"] == "offset":
            kind = "offset" if kind == "payment" else "restore"
        events.append(
            dict(
                sequence=lines[e["charge_id"]].sequence,
                day=e["effective_on"],
                event=kind,
                delta=formatted(e["delta"], b.currency),
            )
        )
    credits = [
        dict(
            number=c.number,
            reference=c.reference,
            date=c.issued_on,
            kind=c.kind,
            items=[take(r, "sequence", "amount", "tax", "after") for r in c.lines["items"]],
        )
        for c in BillCredit.objects.filter(
            bill=b, workspace=b.workspace_id, state="approved"
        ).order_by("issued_on", "pk")
    ]
    return dict(
        **data,
        original=item.original,
        digest=item.digest,
        events=events,
        credits=credits,
        lines=[
            take(line_data(r, b.currency), "sequence", "credit", "current", "paid", "balance")
            for r in b.current_lines
        ],
        contacts=[
            dict(event=x.event, date=x.occurred_on, note=x.public_note, due=x.due_on)
            for x in item.contacts.filter(bill=b).order_by("pk")
        ],
    )

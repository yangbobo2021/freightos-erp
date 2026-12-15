# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read financial report sources without cross-multiplying postings and payments."""

from collections import defaultdict
from decimal import Decimal
from itertools import groupby
from operator import attrgetter

from django.db.models import F, FilteredRelation, Q
from rest_framework.exceptions import ValidationError

from ..localization import message as localized
from ..models import Payment
from .definitions import JOBS, dim
from .jobs import JobRef
from .jobs import dimensions as shipment_dims
from .query import chunks

ZERO = Decimal(0)
# Keep the same precision as ledger.received for a line without payments.
NO_PAYMENT = Decimal("0.00")

JOB_COLUMNS = tuple("shipment__" + k for k in JobRef._fields)
job_values = attrgetter(*JOB_COLUMNS)
DETAIL = (
    "due_on",
    "party",
    "pass_through",
    "service_customer_id",
    "service_customer__name",
    *JOB_COLUMNS,
    "service_posting__plan__case_id",
    "service_posting__plan__case__number",
    "service_posting__plan__case__shipment_id",
    "service_posting__plan__case__workspace_id",
    "service_posting__plan__revision",
    "workspace_id",
)


def job_ref(row):
    return JobRef._make(job_values(row)) if row.shipment_id else None


def service_reference(c):
    pk = c.service_posting__plan__case_id
    if (
        pk
        and c.service_posting__plan__case__workspace_id == c.workspace_id
        and c.service_posting__plan__case__shipment_id == c.shipment_id
    ):
        return pk, c.service_posting__plan__case__number
    return None, None


def service_evidence(c, attrs):
    from .definitions import extra

    pk, n = service_reference(c)
    if pk:
        attrs.append(
            extra(
                "服务工单|Service case",
                f"{n} V{c.service_posting__plan__revision}",
                f"/work/service-cases/{pk}",
            )
        )


def dimensions(c, j):
    if j:
        dims = shipment_dims(j)
    else:
        dims = {k: dim(None) for k in JOBS}
        dims["customer"] = dim(c.service_customer_id, c.service_customer__name)
    return dict(
        **dims,
        job=dim(c.shipment_id, j.number if j else None),
        party=dim(c.party),
        side=dim(c.direction),
        item=dim(c.item),
        service_case=dim(*service_reference(c)),
        currency=dim(c.currency),
        pass_through=dim("yes" if c.pass_through else "no"),
    )


def check_tax(c, tax):
    if tax < 0 or tax > c.amount:
        raise ValidationError(localized("请核对费用的税额 {0}", c.number))
    return tax


def charge_taxes(fees):
    rows = fees.order_by("pk").values_list(
        "pk", "number", "currency", "direction", "amount", "postings__tax_delta", named=True
    )
    for _, events in groupby(rows.iterator(), key=attrgetter("pk")):
        line = next(events)
        total = sum((e.postings__tax_delta for e in events), line.postings__tax_delta or ZERO)
        yield line, check_tax(line, total)


def billed_lines(fees, *, details=False):
    """One row per charge in source order, including charges not yet invoiced.

    Only the posting history can repeat a charge. A bill reservation and an
    open cost accrual each have a uniqueness constraint on charge. Reversed
    receipts and their dates must never duplicate the tax in that history.
    """
    fields = [
        "pk",
        "number",
        "shipment_id",
        "direction",
        "cost_stage",
        "item",
        "currency",
        "invoice",
        "amount",
        "state",
        "bill_id",
        "bill_ref",
        "estimate",
        "accrued",
        "postings__tax_delta",
    ]
    order = ["pk"]
    if details:
        fields.extend(
            (
                "version",
                *DETAIL,
                "created_at",
                "shipment__quote_id",
                "shipment__quote__number",
                "postings__event",
                "postings__effective_on",
                "postings__inferred",
            )
        )
        order = ["-pk", "postings__effective_on", "postings__pk"]
    rows = (
        fees.annotate(
            reserved=FilteredRelation("bill_lines", condition=Q(bill_lines__reserved=True)),
            provision=FilteredRelation("accruals", condition=Q(accruals__state="open")),
        )
        .annotate(
            bill_id=F("reserved__bill_id"),
            bill_ref=F("reserved__bill__reference"),
            estimate=F("reserved__estimate"),
            accrued=F("provision__number"),
        )
        .order_by(*order)
        .values_list(*fields, named=True)
    )
    for _, events in groupby(rows.iterator(), key=attrgetter("pk")):
        c = next(events)
        tax = c.postings__tax_delta if c.postings__tax_delta is not None else ZERO
        issued = c if details and c.postings__event == "invoice" else None
        for e in events:
            tax += e.postings__tax_delta
            if details and issued is None and e.postings__event == "invoice":
                issued = e
        yield c, check_tax(c, tax), issued


def settled_lines(ws, fees):
    # Always sum original decimals, even on databases with floating-point SUM.
    for batch in chunks(billed_lines(fees, details=True), size=800):
        balances = defaultdict(lambda: NO_PAYMENT)
        payments = Payment.objects.filter(
            workspace=ws, charge_id__in=[c.pk for c, _, _ in batch], reversed_reason=""
        )
        for pk, value in payments.values_list("charge_id", "amount"):
            balances[pk] += value
        for c, tax, issued in batch:
            yield c, tax, issued, balances[c.pk]

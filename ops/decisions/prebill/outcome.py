# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Compare each original fee with its own bill, even if that bill has been rewritten."""

from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, F, OuterRef, Subquery
from django.utils import timezone

from ...billing.models import BillCredit, BillLine
from ...ledger import received
from ...money import formatted

POSTED = ("invoiced", "paid")


def attributed(ws):
    """BillLine(edition=1) ∩ current reservations of that same bill. One vote per fee."""
    original = (
        BillLine.objects.filter(
            workspace=ws,
            bill__run_id=OuterRef("run_id"),
            edition=1,
            charge__workspace=ws,
            charge__state__in=POSTED,
            bill__approved_at__isnull=False,
            charge__bill_lines__reserved=True,
            charge__bill_lines__bill_id=F("bill_id"),
        )
        .order_by()
        .values("bill__run_id")
        .annotate(number=Count("pk"))
        .values("number")
    )
    return Subquery(original)


def evidence(req, plan):
    run = plan.run
    ws = req.workspace
    originals = list(
        BillLine.objects.filter(workspace=ws, bill__run=run, edition=1, charge__workspace=ws)
        .select_related("charge", "bill")
        .prefetch_related("charge__payments")
        .order_by("bill_id", "sequence")
    )
    claims = {
        x.charge_id: x
        for x in BillLine.objects.filter(
            workspace=ws, charge_id__in=[line.charge_id for line in originals], reserved=True
        ).select_related("bill")
    }
    replacements = {
        row["charge"]: dict(id=row["replacement"], number=row["replacement_number"])
        for credit in BillCredit.objects.filter(
            workspace=ws, bill__run=run, state="approved", kind="replace"
        )
        for row in credit.lines["items"]
        if row.get("replacement")
    }
    # A new charge added on revision may be valid revenue, but it did not
    # originate in this proposal. Neither does a fee moved to another bill.
    sums = defaultdict(lambda: defaultdict(Decimal))
    lines = []
    for original in originals:
        c, b = original.charge, original.bill
        holder = claims.get(c.pk)
        same = bool(holder and holder.bill_id == b.pk)
        state = b.state
        if not same:
            state = "moved" if holder else "cancelled" if b.state == "cancelled" else "removed"
        elif c.state == "void":
            state = "replaced" if c.pk in replacements else "void"
        posted = bool(same and b.approved_at and c.state in POSTED)
        gross = c.amount if posted else Decimal(0)
        paid = received(c) if posted else Decimal(0)
        values = sums[b.currency]
        values["original"] += original.amount
        values["posted"] += gross
        values["paid"] += paid
        values["balance"] += gross - paid
        lines.append(
            dict(
                charge=c.pk,
                number=c.number,
                bill=b.pk,
                document=b.number,
                version=b.version,
                edition=b.edition,
                state=state,
                currency=b.currency,
                posted=posted,
                day=timezone.localdate(b.approved_at) if posted else None,
                original=formatted(original.amount, b.currency),
                actual=formatted(gross, b.currency) if posted else None,
                tax=formatted(original.tax, b.currency),
                paid=formatted(paid, b.currency) if posted else None,
                moved=dict(id=holder.bill_id, number=holder.bill.number)
                if holder and not same
                else None,
                replacement=replacements.get(c.pk),
            )
        )
    return dict(
        id=run.pk,
        number=run.number,
        method=plan.action,
        originals=len(originals),
        prepared_by=run.snapshot["operator"],
        deferred=run.snapshot["remaining"],
        posted=sum(r["posted"] for r in lines),
        totals=[
            dict(currency=unit, **{k: formatted(x, unit) for k, x in v.items()})
            for unit, v in sorted(sums.items())
        ],
        lines=lines,
    )

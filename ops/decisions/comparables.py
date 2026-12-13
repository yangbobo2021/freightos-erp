# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Historical comparisons are separate from authorization and from the current ledger."""

from datetime import timedelta
from decimal import Decimal
from statistics import median

from django.db.models import Exists, F, OuterRef, Prefetch
from django.utils import timezone

from ..billing.models import BillLine, FreightBill
from ..models import Payment

LIMIT = 40
MINIMUM = 5
DAYS = 365


def mix(lines):
    return sorted(x.item.strip().casefold() for x in lines)


def gap(lines):
    estimate = sum((x.estimate for x in lines), Decimal(0))
    if not estimate:
        return None
    return abs(sum((x.amount for x in lines), Decimal(0)) - estimate) * 100 / estimate


def pct(value):
    return f"{value:.1f}" if value is not None else None


def review(bill):
    day = timezone.localdate()
    ar = bill.direction == "AR"
    lines = (
        BillLine.objects.filter(edition=F("bill__edition")).select_related("charge").order_by("pk")
    )
    if ar:
        bank = Payment.objects.filter(workspace=bill.workspace, reversed_reason="").annotate(
            internal=Exists(
                Payment.objects.filter(pk=OuterRef("pk"), remittance__funds_move__kind="offset")
            )
        )
        lines = lines.prefetch_related(
            Prefetch("charge__payments", queryset=bank, to_attr="settlements")
        )
    query = (
        FreightBill.objects.filter(
            workspace_id=bill.workspace_id,
            party=bill.party,
            currency=bill.currency,
            direction=bill.direction,
            state="issued",
            due_on__gte=day - timedelta(days=DAYS),
            due_on__lt=day,
        )
        .exclude(pk=bill.pk)
        .exclude(credits__state="approved")
        .exclude(contacts__event="disputed")
        .prefetch_related(Prefetch("lines", queryset=lines, to_attr="basis"))
        .order_by("-due_on", "-pk")[: LIMIT * 3]
    )
    examples = []
    deviations = []
    on_time = 0
    profile = mix(bill.current_lines)
    for old in query:
        if not old.basis or any(r.charge.state == "void" for r in old.basis):
            continue
        if ar:
            payments = [p for r in old.basis for p in r.charge.settlements]
            if any(p.internal for p in payments):
                continue
            due = sum(r.amount for r in old.basis)
            settled = sum(p.amount for p in payments if p.paid_on <= old.due_on) >= due
            on_time += int(settled)
            value = settled
        else:
            if mix(old.basis) != profile:
                continue
            variance = gap(old.basis)
            if variance is None:
                continue
            deviations.append(variance)
            value = pct(variance)
        examples.append(dict(id=old.pk, number=old.number, due=str(old.due_on), value=value))
        if len(examples) == LIMIT:
            break
    n = len(examples)
    metric = None
    if n >= MINIMUM:
        metric = pct(Decimal(on_time) * 100 / n if ar else median(deviations))
    return dict(
        count=n,
        minimum=MINIMUM,
        window=DAYS,
        limit=LIMIT,
        scanned=LIMIT * 3,
        kind="on_time" if ar else "gap",
        metric=metric,
        examples=examples,
        current=None if ar else pct(gap(bill.current_lines)),
        on_time=on_time if ar else None,
    )

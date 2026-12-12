# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Recalculate commitments, ownership and on-hand quantities independently of the writer."""

from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.db.models import Exists, OuterRef

from ..models import Workspace
from .models import (
    Bin,
    HandlingJob,
    HandlingLine,
    StockEvent,
    StockLot,
    StockPosition,
    StockPosting,
)


def handling(ws, expected, issues):
    targets = dict(
        Bin.objects.filter(workspace=ws, expected__isnull=False).values_list("expected_id", "pk")
    )
    pending = defaultdict(Decimal)
    allocated = defaultdict(Decimal)
    q = HandlingLine.objects.filter(workspace=ws, job__active=True)
    for job, p, amount in q.values_list("job_id", "position_id", "quantity").iterator():
        pending[job] += amount
        allocated[p] += amount
    for key, total in allocated.items():
        if key not in expected or not 0 < total <= expected[key][1]:
            issues.append(("handling-allocation", key))
    for job in HandlingJob.objects.filter(workspace=ws, active=True).iterator():
        if (
            targets.pop(job.pk, None) != job.target_id
            or pending.pop(job.pk, None) != job.quantity
            or job.state in ("done", "void")
            or job.event_id
        ):
            issues.append(("handling-job", job.pk))
    for key in set(targets) | set(pending):
        issues.append(("handling-orphan", key))


@transaction.atomic
def audit(workspace):
    ws = Workspace.objects.select_for_update().get(pk=workspace.pk)
    issues = []
    transactions = StockPosting.objects.filter(workspace=ws)
    orphans = StockEvent.objects.filter(workspace=ws).filter(
        ~Exists(transactions.filter(event_id=OuterRef("pk")))
    )
    for key in orphans.values_list("id", flat=True):
        issues.append(("empty-event", key))
    expected = {}
    last = {}
    rows = transactions.values_list(
        "pk",
        "position_id",
        "quantity",
        "reservation",
        "after",
        "committed",
        "event__warehouse_id",
        "event__workspace_id",
        "event__owner_id",
        "position__bin__warehouse_id",
        "position__workspace_id",
        "position__lot__contract__owner_id",
        "event__at",
    )
    n = 0
    for (
        key,
        p,
        change,
        allocated,
        after,
        committed,
        warehouse,
        company,
        owner,
        site,
        scope,
        holder,
        at,
    ) in rows.order_by("pk").iterator(chunk_size=2000):
        n += 1
        if company != ws.pk or scope != ws.pk or warehouse != site or owner != holder:
            issues.append(("ownership", key))
        quantity, reserved = expected.get(p, (Decimal(0), Decimal(0)))
        quantity += change
        reserved += allocated
        if quantity != after or reserved != committed or not 0 <= reserved <= quantity:
            issues.append(("posting", key))
        if change:
            if last.get(p, at) > at:
                issues.append(("chronology", key))
            last[p] = at
        expected[p] = (quantity, reserved)
    handling(ws, expected, issues)
    totals = defaultdict(Decimal)
    positions = StockPosition.objects.filter(workspace=ws)
    for p in positions.select_related("lot__contract", "lot__product", "bin").iterator(
        chunk_size=1000
    ):
        if (
            expected.get(p.pk) != (p.quantity, p.reserved)
            or (p.quantity > 0) != (p.state == "active")
            or last.get(p.pk) != p.last_at
        ):
            issues.append(("position", p.pk))
        if (
            p.bin.warehouse_id != p.lot.contract.warehouse_id
            or p.lot.contract.owner_id != p.lot.product.owner_id
            or any(x.workspace_id != ws.pk for x in (p.bin, p.lot, p.lot.contract, p.lot.product))
        ):
            issues.append(("stock-owner", p.pk))
        totals[p.lot_id] += p.quantity
    for lot in StockLot.objects.filter(workspace=ws).iterator(chunk_size=1000):
        if (
            totals.get(lot.pk) != lot.on_hand
            or (lot.state == "empty") != (lot.on_hand == 0)
            or (lot.serial and lot.on_hand not in (0, 1))
        ):
            issues.append(("lot", lot.pk))
    return {
        "workspace": ws.pk,
        "postings": n,
        "positions": len(expected),
        "lots": len(totals),
        "errors": len(issues),
        "first_errors": issues[:50],
    }

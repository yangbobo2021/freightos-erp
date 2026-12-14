# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reconcile matching source numbers without inventing a job allocation or customer debt."""

from collections import defaultdict
from decimal import Decimal
from itertools import batched

from django.db.models import F, Q
from django.utils import timezone

from ..access import FINANCE
from ..billing.identity import identity
from ..ledger import received
from ..models import Role
from ..money import formatted
from .models import OpeningBalance, OpeningOrigin

READERS = (*FINANCE, Role.AUDITOR)
PAGE = 30


def counterparts(workspace, digests):
    """Use the original approved job row, never a reused booking or a house number."""
    records = {}
    for keys in batched(sorted(set(digests) - {""}), 400):
        origins = (
            OpeningOrigin.objects.filter(
                workspace_id=workspace,
                shipment__workspace_id=workspace,
                batch__workspace_id=workspace,
                batch__kind="shipments",
                batch__state="approved",
                batch__claims__workspace_id=workspace,
                batch__claims__active=True,
                batch__claims__kind="job",
                batch__claims__sheet="jobs",
                batch__claims__row=F("row"),
                batch__claims__reference_digest__in=keys,
            )
            .select_related("shipment", "batch")
            .only(
                "row",
                "external",
                "shipment__number",
                "shipment__customer_id",
                "batch__system",
                "batch__cutoff",
            )
        )
        for item in origins:
            lookup = identity("job", item.batch.system, item.external)
            if lookup in keys:
                records[lookup] = item
    return records


def binding(line, batch, candidates):
    if not line.job_key:
        return None
    job = candidates.get(line.job_key)
    state = "unmatched"
    if not line.active:
        state = "returned"
    elif job and batch.cutoff != job.batch.cutoff:
        state = "date"
    elif job and line.direction == "AR" and job.shipment.customer_id != line.customer_id:
        state = "customer"
    elif job and line.job_key == identity("job", batch.system, line.job_reference):
        return dict(
            state="matched",
            reference=line.job_reference,
            shipment=job.shipment_id,
            number=job.shipment.number,
        )
    return dict(state=state, reference=line.job_reference)


def charge_reference(line):
    return binding(line, line.batch, counterparts(line.workspace_id, [line.job_key]))


def lines(job, entry, side):
    lookup = identity("job", entry.batch.system, entry.external)
    rows = OpeningBalance.objects.filter(
        workspace_id=job.workspace_id,
        job_key=lookup,
        batch__workspace_id=job.workspace_id,
        batch__state="approved",
        batch__kind="balances",
        batch__cutoff=entry.batch.cutoff,
        customer__workspace_id=job.workspace_id,
        charge__workspace_id=job.workspace_id,
        charge__service_customer_id=F("customer_id"),
        charge__direction=F("direction"),
        charge__shipment__isnull=True,
        charge__currency=F("currency"),
        charge__amount=F("balance"),
    ).filter(Q(direction="AP") | Q(direction="AR", customer_id=job.customer_id))
    if side:
        rows = rows.filter(direction=side)
    q = (
        rows.select_related("charge", "batch")
        .defer("batch__rows", "batch__data", "batch__summary", "batch__controls")
        .prefetch_related("charge__payments")
        .order_by("-active", "due_on", "pk")
    )
    for line in q.iterator(chunk_size=200):
        if identity("job", line.batch.system, line.job_reference) == lookup:
            yield line


def prior(job, side="", *, start=0, limit=PAGE):
    """Reported position since cutover. AP's carrier need not be the job's customer."""
    today = timezone.localdate()
    entries = []
    groups = defaultdict(lambda: defaultdict(Decimal))
    n = 0
    entry = getattr(job, "continuation", None)
    if (
        entry
        and entry.workspace_id == job.workspace_id
        and entry.batch.workspace_id == job.workspace_id
        and entry.batch.state == "approved"
    ):
        for line in lines(job, entry, side):
            charge = line.charge
            paid = received(charge) if line.active else Decimal(0)
            balance = line.balance - paid if line.active else Decimal(0)
            late = balance > 0 and line.due_on < today
            code = line.currency
            group = groups[line.direction, code]
            if line.active:
                group["carried"] += line.balance
                group["applied"] += paid
                group["open"] += balance
                if late:
                    group["late"] += balance
                if line.held:
                    group["held"] += balance
            else:
                group["returned"] += line.balance
            n += 1
            if start < n <= start + limit:
                entries.append(
                    dict(
                        line=line.pk,
                        row=line.row,
                        batch=line.batch_id,
                        source=line.batch.number,
                        charge=charge.pk,
                        number=charge.number,
                        direction=line.direction,
                        party=charge.party,
                        invoice=line.invoice,
                        currency=code,
                        balance=formatted(line.balance, code),
                        applied=formatted(paid, code),
                        remaining=formatted(balance, code),
                        due_on=line.due_on,
                        late=late,
                        held=line.held,
                        active=line.active,
                    )
                )
    return dict(
        count=n,
        results=entries,
        totals=[
            dict(
                direction=d,
                currency=c,
                **{
                    k: formatted(g[k], c)
                    for k in ("carried", "applied", "open", "late", "held", "returned")
                },
            )
            for (d, c), g in sorted(groups.items())
        ],
    )

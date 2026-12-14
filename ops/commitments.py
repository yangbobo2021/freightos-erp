# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Date-only arrival commitments use the forwarding office's calendar."""

from datetime import date

from django.db.models import Prefetch

from .product import tracked


def shipment_dates(ws, prefix=""):
    from .supply.models import Dispatch

    rows = Dispatch.objects.none()
    if tracked(ws, "supply"):
        rows = (
            Dispatch.objects.filter(workspace=ws)
            .exclude(state="void")
            .only("shipment_id", "state", "deadline")
        )
    # A private attribute avoids populating the ordinary manager with a filtered set.
    return Prefetch(prefix + "order_batches", queryset=rows, to_attr="_dispatch_days")


def reserved(ws, job):
    return (
        tracked(ws, "supply") and job.order_batches.filter(workspace=ws, state="reserved").exists()
    )


def terms(job):
    orders = getattr(job, "_dispatch_days", None)
    if orders is None:
        orders = (
            job.order_batches.filter(workspace_id=job.workspace_id)
            if tracked(job.workspace, "supply")
            else ()
        )
    quoted = job.quote.timing.get("requested") if job.quote_id else None
    return {
        "quote": date.fromisoformat(quoted) if quoted else None,
        "booking": job.accepted_due,
        "instruction": job.requested_on,
        "dispatch": min(
            (d.deadline for d in orders if d.state != "void" and d.deadline), default=None
        ),
    }


def due(job):
    return min(filter(None, terms(job).values()), default=None)

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Only an exact order or tracking reference can identify a physical handover."""

from collections import defaultdict

from django.db.models import Q
from django.db.models.functions import Upper

from ..carriage import service
from ..carriage.models import CarrierOrder
from . import podtext


def refs(order):
    return dict(
        order=order.number.upper(),
        tracking=order.tracking.upper(),
        shipment=order.shipment.number.upper(),
    )


def card(order):
    job = order.shipment
    return dict(
        id=order.pk,
        version=order.version,
        number=order.number,
        tracking=order.tracking,
        carrier=order.carrier,
        state=order.state,
        purpose=order.purpose,
        mode=order.mode,
        path=f"/work/{service.SLUG}/{order.pk}",
        received=order.received,
        expected=order.basis["packages"],
        last_at=order.last_at,
        shipment=dict(
            id=job.pk,
            number=job.number,
            version=job.version,
            stage=job.stage,
            path=f"/shipments/{job.pk}",
        ),
    )


def lookup(item, rows):
    # Include retired and completed orders in ambiguity checks. Reusing a tracking
    # number does not make a previously signed receipt belong to the new order.
    orders, tracking, pairs = set(), set(), set()
    for row in rows:
        data = row["values"]
        if data.get("order"):
            orders.add(data["order"])
        elif data.get("tracking"):
            tracking.add(data["tracking"])
            pairs.add((data["tracking"], data.get("shipment")))
    by_order = {}
    by_ref = defaultdict(list)
    seen = set()
    if orders or tracking:
        current = CarrierOrder.objects.filter(
            workspace=item.workspace, shipment__workspace=item.workspace
        )
        query = Q(number__in=orders)
        if tracking:
            current = current.annotate(code=Upper("tracking"))
            query |= Q(code__in=tracking)
        for order in current.filter(query).select_related("shipment").iterator(chunk_size=100):
            if order.number in orders:
                by_order[order.number] = order
            key = order.tracking.upper()
            if key in tracking:
                # Only a unique match is eligible. Keep at most two records per
                # requested key, even when a carrier recycles the same reference.
                seen.add(key)
                for pair in ((key, None), (key, order.shipment.number.upper())):
                    if pair in pairs and len(by_ref[pair]) < 2:
                        by_ref[pair].append(order)
    for row in rows:
        values = row["values"]
        exact = values.get("order")
        receipt = values.get("tracking")
        row["match"] = None
        row["missing"] = [f for f in podtext.REQUIRED if f not in values]
        if not exact and not receipt:
            row["problem"] = "reference"
            continue
        candidates = [by_order.get(exact)] if exact else by_ref[(receipt, values.get("shipment"))]
        matched = [
            r for r in candidates if r and all(values.get(k, v) == v for k, v in refs(r).items())
        ]
        if len(matched) != 1:
            known = any(candidates) if exact else receipt in seen
            row["problem"] = "ambiguous" if matched else "mismatch" if known else "unknown"
            continue
        order = matched[0]
        row["match"] = card(order)
        row["problem"] = "" if order.state == "moving" else "inactive"
    return rows

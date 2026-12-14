# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Quantity evidence at shipment grain. Never infer pieces from a milestone date."""

from ..carriage.models import CarrierOrder, DeliveryVariance
from .definitions import Measure, extra

MEASURES = (
    Measure(
        "delivery_review",
        "交付件数待核票数|Delivery quantity pending",
        note="存在短少核对单，尚未独立核准。|A delivery discrepancy still requires verification or approval.",
    ),
    Measure(
        "undelivered",
        "未交付结案票数|Jobs closed without delivery",
        note="所选单票当前已核准未交付结案，不计入待签收、签收或核准减量。|Selected shipments closed without delivery. Excluded from open deliveries, receipts and partial reductions.",
    ),
    Measure(
        "reduced",
        "核准减量票数|Jobs reduced",
        note="客户同意且已核准的交付件数小于原委托，包含已签收。|Customer-authorized quantity below booked pieces. Includes completed deliveries.",
    ),
    Measure(
        "shortfall",
        "核准减量件数|Approved reduction",
        "件|pcs",
        note="逐票按原委托减核准交付量，不用其他货物的溢收抵销。|Booked less approved per shipment. Surplus on other cargo cannot offset a shortfall.",
    ),
    Measure(
        "signed_pieces",
        "实际签收件数|Signed pieces",
        "件|pcs",
        mode="observed",
        note="仅计已签收且有完整末端凭单件数的单票，不以原订量推算。|Completed jobs with explicit receipt quantities. No estimates from bookings.",
    ),
    Measure(
        "unquantified",
        "缺签收件数票数|Jobs without signed quantity",
        note="有签收日期，但未留完整签收件数。|Delivery date recorded without a complete signed quantity.",
    ),
)


class Receipts:
    def __init__(self, ws, ids):
        self.cases = {
            s: (k, n, state, qty, received)
            for s, k, n, state, qty, received in DeliveryVariance.objects.filter(
                workspace=ws, shipment_id__in=ids
            ).values_list(
                "shipment_id",
                "pk",
                "number",
                "state",
                "contents__packages",
                "contents__receipt__pieces",
            )
        }
        self.orders = {
            s: (k, n, received)
            for s, k, n, received in CarrierOrder.objects.filter(
                workspace=ws, shipment_id__in=ids, purpose="last", state="done"
            ).values_list("shipment_id", "pk", "number", "received")
        }

    def add(self, j, values, details):
        delivered = values["delivered"]
        signed = None
        reduction = 0
        pending = False
        no_delivery = False
        if entry := self.cases.get(j.pk):
            pk, number, state, approved, received = entry
            pending = state in ("open", "review")
            path = f"/work/delivery-variances/{pk}"
            details.append(extra("交付核对|Delivery scope", number, path))
            no_delivery = state == "undelivered"
            if no_delivery:
                details.append(
                    extra("未交付结案 · 原件数|Closed without delivery · booked", j.packages, path)
                )
            if state in ("approved", "delivered") and approved is not None:
                reduction = max(0, j.packages - approved)
                details.append(
                    extra("原委托 / 核准交付|Booked / approved", f"{j.packages} / {approved}", path)
                )
            if delivered and state == "delivered":
                signed = received
        if delivered and (order := self.orders.get(j.pk)):
            pk, number, signed = order
            details.append(extra("末端凭单|Final receipts", number, f"/work/carrier-orders/{pk}"))
        if delivered:
            details.append(extra("实收件数|Signed pieces", signed if signed is not None else "—"))
        values.update(
            delivery_review=pending,
            undelivered=no_delivery,
            reduced=bool(reduction),
            shortfall=reduction,
            signed_pieces=signed,
            unquantified=delivered and signed is None,
        )

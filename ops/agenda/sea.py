# SPDX-FileCopyrightText: 2026 yangbobo2021
"""An order expiring before actual collection is a decision, not a new delivery."""

from datetime import timedelta

from django.db.models import Exists, OuterRef, Q

from ..access import LEADS, OPERATIONS
from ..models import Role, Stage
from ..sea.models import OceanBill, SeaUnit


def orders(ctx):
    if ctx.role not in (*OPERATIONS, Role.DISPATCH, Role.SERVICE, Role.WAREHOUSE):
        return
    pending = SeaUnit.objects.filter(booking_id=OuterRef("booking_id"), workspace=ctx.ws).exclude(
        state__in=("out", "stripped", "returned", "void")
    )
    records = (
        OceanBill.objects.filter(
            state="released",
            workspace=ctx.ws,
            valid_until__lte=ctx.now + timedelta(hours=48),
            booking__state__in=("confirmed", "moving", "received"),
        )
        .filter((Q(part=None) & Exists(pending)) | Q(part__active=True))
        .exclude(part__shipment__stage__in=(Stage.CANCELLED, Stage.DELIVERED, Stage.CLOSED))
        .select_related("booking__consol", "part__shipment")
    )
    for bill in records.iterator(chunk_size=250):
        b = bill.booking
        j = bill.part.shipment if bill.part_id else None
        overdue = bill.valid_until <= ctx.now
        yield ctx.signal(
            bill,
            "sea_order",
            "sea",
            "提货期限已过|Delivery order expired"
            if overdue
            else "提货期限将至|Delivery order expiring",
            f"/work/ocean-bills/{bill.pk}",
            "分单尚未登记签收。|House delivery is not recorded."
            if j
            else "主单仍有未提离的装载单元。|Units remain to be collected under this master.",
            "核对实际交接与提货期限。尚未交接时，须先向签发方核实延期。|Check actual handover and expiry. Verify any extension with the issuer before outstanding collection.",
            due=bill.valid_until,
            priority=0 if bill.valid_until <= ctx.now + timedelta(hours=6) else 1,
            owner=j.owner_id if j else None,
            review=ctx.role in LEADS,
            refs=[
                b.number,
                b.consol.mbl,
                bill.reference,
                bill.delivery_order,
                j.number if j else None,
            ],
            shipment=j.pk if j else None,
            customer=j.customer_name if j else b.consol.carrier,
        )

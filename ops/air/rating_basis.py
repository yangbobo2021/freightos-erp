# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Compose the current transport and financial evidence for a single air waybill."""

from django.db.models import F, Prefetch
from django.http import Http404

from .. import pricing
from ..billing.models import BillLine
from ..boards.freight import amount_text, canonical_digest
from ..models import Charge
from ..money import formatted
from ..movement import LABELS, Basis
from .common import ACTIVE, Amount
from .papers import waybill


def choices(file):
    options = [dict(key="master", label=file.waybill.code, side="AP", house=None)]
    # A withdrawn air file can outlive a shipment that has since been rebooked as direct.
    # The originally filed label, unlike the live shipment, remains fixed.
    for h in file.houses.only("pk", "label", "file_id").order_by("pk"):
        options.append(
            dict(
                key="direct" if h.label == file.waybill.code else f"h{h.pk}",
                label=h.label,
                side="AR",
                house=h.pk,
            )
        )
    return options


def resolve(choices, key):
    for row in choices:
        if row["key"] == key:
            return row
    raise Http404


def deal(job, side):
    q = job.quote
    if (
        not q
        or q.workspace_id != job.workspace_id
        or q.customer_id != job.customer_id
        or q.state != "won"
        or q.mode != "air"
    ):
        return None
    k = "sell" if side == "AR" else "buy"
    line = next(pricing.entries(q))
    info = dict(
        id=q.pk,
        number=q.number,
        carrier=q.carrier,
        currency=q.currency,
        freight=formatted(line[k], q.currency, pricing.places(q, q.currency)),
        basis=q.basis,
        quantity=amount_text(line["units"]),
    )
    if q.basis in (Basis.KG, Basis.CHARGEABLE):
        rated = pricing.rated(q, line["units"], k)
        info.update(
            kg=rated["units"],
            rate=rated["unit"],
            higher=rated["higher"],
            minimum=formatted(
                getattr(q, "minimum_" + k), q.currency, pricing.places(q, q.currency)
            ),
            floor=rated["floor"],
        )
    return info


def source_charge(c):
    code = c.currency
    result = dict(
        id=c.pk,
        number=c.number,
        job=c.shipment_id,
        party=c.party,
        item=c.item,
        currency=code,
        amount=formatted(c.amount, code),
        # Payment alone changes neither the waybill nor the booked amount.
        state="estimated" if c.state == "estimated" else "invoiced",
        invoice=c.invoice,
        freight=c.item.strip().casefold() == LABELS["air"].casefold(),
    )
    if c.reserved:
        line = c.reserved[0]
        b = line.bill
        result["bill"] = dict(
            id=b.pk,
            number=b.number,
            reference=b.reference,
            edition=b.edition,
            state=b.state,
            amount=formatted(line.amount, code),
            tax=formatted(line.tax, code),
            estimate=formatted(line.estimate, code),
        )
    return result


def charges(ws, jobs, side):
    reserved = BillLine.objects.filter(
        workspace=ws, bill__workspace=ws, reserved=True, edition=F("bill__edition")
    ).select_related("bill")
    rows = (
        Charge.objects.filter(
            workspace=ws,
            shipment_id__in=jobs,
            direction=side,
            pass_through=False,
            opening_balance__isnull=True,
        )
        .exclude(state="void")
        .prefetch_related(Prefetch("bill_lines", queryset=reserved, to_attr="reserved"))
        .order_by("shipment_id", "pk")
    )
    return [source_charge(c) for c in rows.iterator(chunk_size=500)]


def current(file, scope):
    houses = file.houses.select_related("shipment__quote").prefetch_related("loads").order_by("pk")
    orders = file.bookings.filter(state__in=ACTIVE).prefetch_related("hops__flight").order_by("pk")
    if scope["house"]:
        houses = houses.filter(pk=scope["house"])
        orders = orders.filter(loads__house_id=scope["house"], loads__pieces__gt=0)
    houses = list(houses)
    orders = list(orders)
    single = houses[0] if scope["house"] else None
    jobs = [h.shipment for h in houses]
    side = scope["side"]
    return dict(
        label=scope["label"],
        side=side,
        carrier=file.consol.carrier,
        scope=scope["key"],
        cargo=Amount.of(single or file).payload(),
        transport=waybill(
            file, houses, orders, single if single and not single.shipment.direct else None
        ),
        schedule_review=any(o.review for o in orders),
        jobs=[
            dict(
                id=h.shipment_id,
                number=h.shipment.number,
                label=h.label,
                customer=h.shipment.customer_name,
                quote=deal(h.shipment, side),
            )
            for h in houses
        ],
        charges=charges(file.workspace_id, [j.pk for j in jobs], side),
    )


def changes(stored, current):
    result = []
    for key in ("transport", "jobs", "charges"):
        if stored[key] != current[key]:
            result.append(key)
    return result


def signature(file, basis, previous):
    last = (previous.pk, previous.version) if previous else ()
    return canonical_digest(file.workspace_id, file.pk, file.state, basis, last)

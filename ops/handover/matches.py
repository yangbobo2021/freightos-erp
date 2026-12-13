# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Suggest local records only. Evidence is explicit and never commits a match."""

from decimal import Decimal

from django.db.models import Q

from ..models import Shipment, Stage
from ..movement import REVIEWED
from .models import ExchangeHouse


def prior_arrivals(w, x):
    return dict(
        ExchangeHouse.objects.filter(
            transfer__workspace=x.workspace,
            transfer__link__destination=w,
            transfer__state="accepted",
            source_id__in=x.houses.values("source_id"),
            arrival__workspace=w,
        )
        .order_by("pk")
        .values_list("source_id", "arrival_id")
    )


def hints(w, x):
    lane = x.payload["lane"]
    route = {k: lane[k] for k in ("origin", "destination", "mode")}
    active = Shipment.objects.filter(workspace=w).select_related("customer")
    earlier = prior_arrivals(w, x)
    options = []
    for index, (source, h) in enumerate(
        zip(
            x.houses.order_by("position").values_list("source_id", flat=True),
            x.payload["houses"],
            strict=True,
        ),
        1,
    ):
        matched = earlier.get(source)
        exact = {
            j.pk: j
            for j in active.filter(Q(pk=matched) | (Q(hbl=h["hbl"]) if h["hbl"] else Q(pk=None)))
        }
        weight = Decimal(h["weight"])
        volume = Decimal(h["volume"])
        condition = Q(weight=weight, volume=volume, packages=h["pieces"])
        if h.get("reference"):
            condition |= Q(reference=h["reference"])
        close = (
            active.filter(condition, **route)
            .exclude(stage__in=[Stage.CLOSED, Stage.CANCELLED])
            .exclude(pk__in=exact)
            .order_by("-updated_at", "-pk")[:8]
        )
        choices = []
        for j in [*exact.values(), *close]:
            signals = []
            if j.pk == matched:
                signals.append("previous")
            if h["hbl"] and h["hbl"] == j.hbl:
                signals.append("house")
            if h.get("reference") and j.reference == h["reference"]:
                signals.append("reference")
            if (weight, volume, h["pieces"]) == (j.weight, j.volume, j.packages):
                signals.append("quantity")
            if j.goods.casefold() == h["goods"].casefold():
                signals.append("goods")
            choices.append(
                dict(
                    id=j.pk,
                    number=j.number,
                    customer=j.customer.pk,
                    name=j.customer.name,
                    direction=j.direction,
                    stage=j.stage,
                    hbl=j.hbl,
                    signals=signals,
                    priority=sum(
                        {"previous": 100, "house": 50, "reference": 8, "quantity": 4, "goods": 1}[s]
                        for s in signals
                    ),
                )
            )
        options.append(
            {
                "position": index,
                "review": h["category"] in REVIEWED,
                "choices": sorted(choices, key=lambda v: (-v["priority"], v["id"])),
            }
        )
    return options

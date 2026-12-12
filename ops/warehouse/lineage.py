# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Preserve lot ancestry across processing, returns and inter-site receipts."""

from django.db.models import Q

from ..access import revise
from ..boards.base import table
from ..boards.freight import ensure
from . import common as c
from .models import LotLink, StockLot, StockRestriction


def descendants(ws, roots):
    visited = set(roots)
    next_ids = list(visited)
    while next_ids:
        children = set()
        for i in range(0, len(next_ids), 400):
            children.update(
                LotLink.objects.filter(
                    workspace=ws, origin_id__in=next_ids[i : i + 400]
                ).values_list("result_id", flat=True)
            )
        next_ids = list(children - visited)
        visited.update(next_ids)
    return StockLot.objects.filter(workspace=ws, pk__in=visited)


def connect(board, source, task, origins, results):
    from .holds import attach

    parents = {p.pk: p for p in origins}
    targets = {v.pk: v for v in results}
    ids = {v.contract.owner_id for v in (*parents.values(), *targets.values())}
    ensure(
        parents
        and targets
        and len(ids) == 1
        and all(v.workspace_id == board.ws.pk for v in (*parents.values(), *targets.values())),
        "来源、产物与货主不符。",
    )
    # Destinations are always fresh intake lots created by this operation.
    ensure(max(parents) < min(targets), "衍生批次须晚于原始批次。")
    LotLink.objects.bulk_create(
        [
            LotLink(
                workspace=board.ws,
                origin_id=p,
                result_id=v,
                source=source,
                related=task.pk,
                reference=task.number,
            )
            for p in parents
            for v in targets
        ],
        batch_size=300,
    )
    active = StockRestriction.objects.filter(
        affected__lot_id__in=parents, state="active"
    ).distinct()
    for hold in active:
        # A batch-wide notice may already have attached itself during intake.
        related = set(hold.affected.values_list("lot_id", flat=True))
        others = [t for t in targets.values() if t.pk not in related]
        if others:
            attach(hold, others)
            revise(hold)
            board.face_products = getattr(board, "face_products", set()) | {
                x.product_id for x in others
            }


def trace(lot):
    q = (
        LotLink.objects.filter(Q(origin=lot) | Q(result=lot))
        .select_related("origin__product", "result__product")
        .order_by("-pk")[:200]
    )
    return (
        table(
            "加工及交接关系|Lot genealogy",
            ["来源|Origin", "SKU", "作业|Operation", "衍生批次|Derived lot", "SKU"],
            [
                [
                    c.lot_label(x.origin),
                    x.origin.product.sku,
                    reference(x),
                    c.lot_label(x.result),
                    x.result.product.sku,
                ]
                for x in q
            ],
        )
        if q
        else None
    )


def reference(x):
    from ..boards.base import cell, route

    return cell(x.reference, route(x.source, x.related))

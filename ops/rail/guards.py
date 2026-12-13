# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Protect source facts even when changed through another workbench."""

from django.utils import timezone

from ..boards.freight import ensure
from ..models import Stage
from ..movement import LANE_FIELDS


def uncommitted(job):
    if job:
        ensure(
            not job.rail_orders.exclude(state="void").exists(),
            "该票已有铁路委托，请先处理铁路余量和承运回复。",
        )


def protect(job, attrs):
    if job and any(k in attrs and attrs[k] != getattr(job, k) for k in ("shipper", "consignee")):
        ensure(
            not job.rail_orders.filter(
                plans__notes__state__in=("draft", "verified", "accepted")
            ).exists(),
            "运单已引用收发货方。",
        )
    if job and any(
        k in attrs and attrs[k] != getattr(job, k)
        for k in (
            "customer",
            *LANE_FIELDS,
            "quantity",
            "equipment",
            "category",
            "goods",
            "packages",
            "weight",
            "volume",
            "ready_on",
        )
    ):
        uncommitted(job)


def protect_box(box):
    if box:
        ensure(
            not box.rail_stays.filter(state__in=("review", "open")).exists(),
            "该箱仍有在站占用时段待核实。",
        )
        ensure(
            not box.rail_lots.filter(reason="").exclude(order__state__in=("void", "done")).exists(),
            "该箱仍有铁路承运安排。",
        )


def guard_step(job, target, day):
    if target == Stage.CANCELLED:
        uncommitted(job)
        return
    if target not in (
        Stage.BOOKED,
        Stage.LOADED,
        Stage.DEPARTED,
        Stage.ARRIVED,
        Stage.DELIVERED,
        Stage.CLOSED,
    ):
        return
    from . import orders

    rows = list(
        orders.active(job).select_related("leg", "origin", "destination", "operator", "shipment")
    )
    if not rows:
        return
    if target in (Stage.BOOKED, Stage.LOADED, Stage.DEPARTED):
        ensure(all(r.state in orders.APPROVED for r in rows), "请先核实全部铁路订舱及改订回复。")
        if target != Stage.BOOKED:
            for r in {x.leg_id: x for x in rows}.values():
                orders.balances(r, complete=True)
            for r in rows:
                orders.validate_booking(r)
    if target == Stage.DEPARTED:
        ensure(all(r.state == "planned" for r in rows), "请先复核全部铁路配载。")
        from .models import RailLoad

        for r in rows:
            first = RailLoad.objects.filter(
                hop__plan__order=r, hop__plan__state="active", hop__seq=1
            )
            expected = first.count()
            ensure(
                expected
                and not first.filter(state="held").exists()
                and first.filter(coverage__active=True, coverage__note__state="accepted").count()
                == expected,
                "铁路首段仍有待签认的运单。",
            )
    if target == Stage.ARRIVED:
        if day:
            from .models import RailHop

            ensure(
                not any(
                    timezone.localdate(at) > day
                    for at in RailHop.objects.filter(
                        plan__order__in=rows, state="done"
                    ).values_list("unloaded_at", flat=True)
                    if at
                ),
                "全程到达早于铁路交清。",
            )
        ensure(all(r.state in ("arrived", "done") for r in rows), "请先完成铁路到站交接。")
    if target in (Stage.DELIVERED, Stage.CLOSED):
        ensure(all(r.state == "done" for r in rows), "铁路委托尚未交付。")
        from .delivery import require_receipts

        require_receipts(rows, day)
    if target == Stage.CLOSED:
        from .models import RailDebit, RailStay, RailWaiver

        ensure(
            not RailDebit.objects.filter(
                stay__shares__order__in=rows,
                active=True,
                bill__state__in=("draft", "approved", "disputed"),
            ).exists(),
            "尚有铁路站点费用或异议待处理。",
        )
        ensure(
            not RailWaiver.objects.filter(stay__shares__order__in=rows, state="draft").exists(),
            "请先核实铁路停计申请。",
        )

        ensure(
            not RailStay.objects.filter(
                shares__order__in=rows, state__in=("review", "open")
            ).exists(),
            "请先完成铁路在站占用核实。",
        )

# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..boards.freight import ensure
from ..models import Stage
from ..movement import LANE_FIELDS, Mode
from .models import RiverLot


def uncommitted(job):
    if job:
        ensure(
            not job.river_orders.exclude(state="void").exists(),
            "该票已有内河委托，请核实原分配与承运回复。",
        )


def protect(job, attrs):
    if job and any(
        k in attrs and attrs[k] != getattr(job, k)
        for k in (
            *LANE_FIELDS,
            "customer",
            "category",
            "equipment",
            "quantity",
            "packages",
            "weight",
            "volume",
            "goods",
            "ready_on",
            "shipper",
            "consignee",
        )
    ):
        uncommitted(job)


def protect_empty(ws, code):
    if code:
        ensure(
            not RiverLot.objects.filter(workspace=ws, order__service="empty", reason="", code=code)
            .exclude(order__state__in=("void", "done"))
            .exists(),
            "该箱正在进行内河空箱调拨。",
        )


def protect_box(box):
    if box:
        ensure(
            not box.river_lots.filter(reason="")
            .exclude(order__state__in=("void", "done"))
            .exists(),
            "该箱已有内河委托。",
        )


def guard_step(job, target, day):
    from . import orders

    if target == Stage.CANCELLED:
        uncommitted(job)
        return
    rows = list(
        orders.active(job).select_related(
            "shipment", "customer", "origin", "destination", "operator", "leg"
        )
    )
    if not rows:
        return
    if target in (Stage.BOOKED, Stage.LOADED, Stage.DEPARTED):
        ensure(all(x.state in orders.BOOKED for x in rows), "请先获得全部内河承运确认。")
        if target != Stage.BOOKED:
            segments = set(
                job.legs.filter(mode=Mode.RIVER, void_reason="").values_list("pk", flat=True)
            )
            ensure(not segments or segments == {x.leg_id for x in rows}, "尚有内河段没有对应委托。")
            for r in {x.leg_id: x for x in rows}.values():
                orders.balance(r, complete=True)
            for r in rows:
                orders.validate(r)
    if target == Stage.DEPARTED:
        ensure(all(x.state == "planned" for x in rows), "请先确认驳运配载。")
        from .routes import check_allocated

        for r in rows:
            check_allocated(r)
    if target == Stage.ARRIVED:
        ensure(all(x.state in ("arrived", "done") for x in rows), "请先完成内河到站交接。")
        from django.utils import timezone

        from .models import RiverMovement

        last = (
            RiverMovement.objects.filter(load__lot__order__in=rows, kind="unload")
            .order_by("-at")
            .first()
        )
        ensure(
            last and (not day or timezone.localdate(last.at) <= day), "单票到达早于内河实际交接。"
        )
    if target in (Stage.DELIVERED, Stage.CLOSED):
        ensure(all(x.state == "done" for x in rows), "内河委托尚未交清。")
        from .receipts import valid

        valid(rows, day)
        if target == Stage.CLOSED:
            from .variances import allow_close

            allow_close(rows)

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Keep airwaybill custody and shipment milestones consistent across entry points."""

import re

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import revise
from ..models import Stage
from .common import CONFIRMED, Amount, demand
from .models import House, Waybill


def waybill_code(prefix, start):
    return f"{prefix}-{start:07d}{start % 7}"


def canonical(value):
    raw = re.sub(r"[ -]", "", value)
    if re.fullmatch(r"[0-9]{11}", raw) and int(raw[3:10]) % 7 == int(raw[10]):
        return raw[:3] + "-" + raw[3:]
    raise ValidationError({"mbl": "请录入含正确校验位的 11 位航空主单号。"})


def protect_master(serializer, attrs):
    current = serializer.instance
    if current and current.mode == "air":
        if current.airfiles.exclude(state="cancelled").exists():
            for key in (
                "mode",
                "direction",
                "mbl",
                "carrier",
                "vessel",
                "voyage",
                "etd",
                "eta",
                "cutoff",
                "origin",
                "destination",
            ):
                demand(
                    key not in attrs or attrs[key] == getattr(current, key),
                    "航空档案已锁定，请在空运业务中处理变更。",
                )
        if current.waybills.filter(state="issued").exists():
            for key in ("mode", "mbl", "carrier"):
                demand(
                    key not in attrs or attrs[key] == getattr(current, key),
                    "此航空主单已领用，请先处理号段库存。",
                )
    if serializer.value(attrs, "mode") != "air":
        return
    raw = serializer.value(attrs, "mbl") or ""
    # External booking aliases remain usable during preparation. A formal file needs an AWB.
    if not raw or (current and current.mbl == raw and current.mode == "air"):
        return
    if re.fullmatch(r"[0-9 -]+", raw):
        value = canonical(raw)
        demand(
            not Waybill.objects.filter(
                workspace=serializer.context["request"].workspace, code=value
            ).exists(),
            "该号码已纳入主单管理，请在主单号库领用。",
        )
        attrs["mbl"] = value


def linked(job):
    if job.mode != "air" or not job.consol_id:
        return None
    return (
        House.objects.filter(shipment=job)
        .exclude(file__state="cancelled")
        .select_related("file")
        .first()
    )


def finish_handovers(file):
    pending = file.houses.filter(released_at=None)
    if pending.exclude(shipment__stage=Stage.UNDELIVERED).exists():
        # Invalidate a release form open in another browser after the exception.
        if pending.filter(shipment__stage=Stage.UNDELIVERED).exists():
            revise(file)
        return
    revise(file, state="completed" if pending.exists() else "released")


def protect_shipment(serializer, attrs):
    job = serializer.instance
    group = serializer.value(attrs, "consol")
    if group and group.mode == "air" and (not job or group.pk != job.consol_id):
        demand(
            not group.airfiles.exclude(state="cancelled").exists(),
            "该航空档案已锁定，不能追加分单。",
        )
    if not job or not linked(job):
        return
    for key in (
        "consol",
        "hbl",
        "booking",
        "direct",
        "goods",
        "packages",
        "volume",
        "weight",
        "origin",
        "destination",
        "direction",
        "mode",
        "category",
        "customer",
        "quantity",
        "equipment",
        "shipper",
        "consignee",
    ):
        demand(
            key not in attrs or attrs[key] == getattr(job, key),
            "已核对航空档案，请保留主分单资料。",
        )


def protect_milestone(job, target, day=None):
    house = linked(job)
    if house is None:
        return
    demand(target != Stage.CANCELLED, "请先处理航空档案及关联订舱。")
    if target in (Stage.BOOKED, Stage.LOADED, Stage.DEPARTED, Stage.ARRIVED):
        orders = list(
            house.loads.filter(booking__state__in=CONFIRMED, pieces__gt=0)
            .select_related("booking")
            .prefetch_related("booking__hops")
        )
        demand(Amount.total(orders) == Amount.of(house), "此分单在航空档案中仍有未确认的舱位。")
        for load in orders:
            booking = load.booking
            demand(not booking.review, "请先完成航班变更核对。")
            hops = sorted([h for h in booking.hops.all() if h.active], key=lambda h: h.sequence)
            if target == Stage.LOADED:
                demand(hops[0].accepted, "请在航空订舱中登记地勤回执或完成配载收运。")
            if target == Stage.DEPARTED:
                demand(hops[0].depart, "请先记录首段航班的实际起飞。")
            if target == Stage.ARRIVED:
                demand(hops[-1].state == "completed", "所有拆分航班均需核对到货。")
            at = {
                Stage.LOADED: hops[0].accepted,
                Stage.DEPARTED: hops[0].depart,
                Stage.ARRIVED: hops[-1].arrive,
            }.get(target)
            if at and day:
                demand(day >= timezone.localdate(at), "全程节点不能早于航空交接记录。")
    if target in (Stage.RELEASED, Stage.DELIVERED, Stage.CLOSED):
        demand(house.released_at, "请先在航空档案完成分单放货。")
        if day:
            demand(day >= timezone.localdate(house.released_at), "放行或签收日期早于航空放货。")

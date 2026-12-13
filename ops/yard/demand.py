# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Validate vehicles, source records and the relevant stop before allocating yard time."""

import unicodedata
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from ..boards.freight import ensure
from ..models import Stage
from ..road import dispatch, routing
from ..sea.loads import box_code
from . import common as c
from .models import YardVisit

MINUTE = timedelta(minutes=1)
STATES = {
    "booked": "已预约|Booked",
    "risk": "请改约|Needs rescheduling",
    "cancelled": "已取消|Cancelled",
    "missed": "未到|No show",
    "waiting": "已报到|Checked in",
    "inside": "在场|On site",
    "done": "已离场|Departed",
    "refused": "拒绝入场|Refused",
}
OPEN = ("booked", "risk")
INSIDE = ("waiting", "inside")
CURRENT = (*OPEN, *INSIDE)
MEASURES = {
    "none": "不称重|None",
    "in": "进场称重|Inbound",
    "out": "出场称重|Outbound",
    "pair": "进出双磅|Inbound and outbound",
}
BAYS = {
    "load": ("dock", "pad"),
    "unload": ("dock", "pad"),
    "both": ("dock", "pad"),
    "drop": ("pad",),
    "pull": ("pad",),
    "park": ("park",),
    "weigh": ("scale",),
    "strip": ("dock", "pad"),
    "stuff": ("dock", "pad"),
    "care": ("wash", "care"),
}
POLICIES = {
    "early": "最早可用|First available",
    "steady": "预留历史缓冲|Historical buffer",
    "spread": "分散作业负荷|Balance utilisation",
}
PHASES = {
    "in": "进闸|Gate in",
    "out": "出闸|Gate out",
    "weigh_in": "入场过磅|Weigh in",
    "weigh_out": "出场过磅|Weigh out",
    "service": "主要作业|Handling",
}
DETAILS = (
    "yard",
    "customer",
    "order",
    "shipment",
    "reference",
    "carrier",
    "driver",
    "plate",
    "trailer",
    "service",
    "vehicle",
    "height",
    "gross",
    "cargo",
    "category",
    "equipment",
    "box",
    "powered",
    "weighing",
    "duration",
)
JOINS = (
    "yard__site__warehouse",
    "yard__operator",
    "order__container",
    "order__shipment",
    "shipment",
    "customer",
    "carrier",
)


def identity(value):
    return "".join(x for x in unicodedata.normalize("NFKC", value).upper() if x.isalnum())


def prepare(ws, d):
    values = {k: d[k] for k in DETAILS}
    for key in ("driver", "plate", "trailer"):
        v = values[key]
        token = identity(v)
        ensure(not v or 1 <= len(token) <= 60, "请核实司机和车牌标识。")
        values[key + "_key"] = token
    ensure(values["plate_key"] != values["trailer_key"], "动力车和挂车号不能相同。")
    if values["box"]:
        values["box"] = box_code(values["box"])
    if values["order"] and not values["shipment"]:
        values["shipment"] = values["order"].shipment
    return YardVisit(workspace=ws, **values)


def match_shift(r, shift):
    return (
        shift.power.kind == r.vehicle
        and identity(shift.power.registration) == r.plate_key
        and identity(shift.trailer.registration if shift.trailer_id else "") == r.trailer_key
        and r.driver_key
        in {identity(shift.driver.code), identity(shift.partner.code) if shift.partner_id else None}
        and (not shift.fleet.partner_id or shift.fleet.partner_id == r.carrier_id)
        and r.height >= max(shift.power.overall, shift.trailer.overall if shift.trailer_id else 0)
        and r.gross >= shift.power.tare + (shift.trailer.tare if shift.trailer_id else 0) + r.cargo
    )


def source(r):
    order = r.order
    if not order:
        return None
    ensure(
        order.customer_id == r.customer_id and order.shipment_id == r.shipment_id,
        "请核对取送委托、客户及单票。",
    )
    pickup = order.loading_id == r.yard.site_id
    ensure(pickup or order.unloading_id == r.yard.site_id, "公路委托不经过本场站。")
    ensure(
        r.service in (("load", "pull", "stuff") if pickup else ("unload", "drop", "strip")),
        "取送方向与场站服务不符。",
    )
    ensure(
        order.state in ("planned", "released", "collected")
        and order.category == r.category
        and r.cargo >= order.gross,
        "请核对派车状态、货类及预约货重。",
    )
    ensure(
        not order.container_id
        or (
            not order.container.returned
            and r.box == order.container.code
            and r.equipment == order.equipment
        ),
        "提送委托的实箱信息不符。",
    )
    stop = (
        order.stops.filter(place=r.yard.site, kind="pickup" if pickup else "drop")
        .exclude(state__in=["void", "diverted", "complete"])
        .exclude(run__state__in=routing.END_STATES)
        .select_related(
            "run__shift__driver",
            "run__shift__partner",
            "run__shift__power",
            "run__shift__trailer",
            "run__shift__fleet",
            "order",
        )
        .first()
    )
    ensure(
        stop and match_shift(r, stop.run.shift), "请核对在用运次、司机代码、承运人、车牌与总重。"
    )
    ensure(
        not YardVisit.objects.filter(order=order, yard=r.yard, state__in=CURRENT)
        .exclude(pk=r.pk)
        .exists(),
        "此取送委托在本场站已有未完预约。",
    )
    return stop


def validate(r):
    y = r.yard
    site = y.site
    c.usable(y)
    ensure(r.service in y.services, "场站未开通该项服务。")
    ensure(r.customer.active and (not r.carrier_id or r.carrier.active), "客户或承运人已停用。")
    ensure(
        r.vehicle in site.classes
        and (not site.clearance or r.height <= site.clearance)
        and (not site.gross or r.gross <= site.gross)
        and r.gross > r.cargo,
        "请核对可进场车型、车辆外高、含货总重与货重。",
    )
    ensure(not r.powered or r.equipment.endswith("RF"), "供电要求与箱型不一致。")
    ensure(not r.box or r.equipment, "请核实箱型。")
    ensure(r.service != "weigh" or r.weighing == "none", "单独称重请将附加称重设为无。")
    ensure(
        r.weighing != "pair" or r.service in ("load", "unload", "drop", "pull", "stuff", "strip"),
        "双磅差重需单向收发业务。",
    )
    if r.shipment_id:
        j = r.shipment
        ensure(
            j.customer_id == r.customer_id and j.stage not in (Stage.CANCELLED, Stage.CLOSED),
            "单票客户或状态不符。",
        )
        ensure(j.category == r.category, "预约货类与单票不符。")
        if r.box:
            ensure(
                j.equipment == r.equipment
                and j.containers.filter(returned=False, code=r.box).exists(),
                "请核实单票对应的实箱。",
            )
    return source(r)


def compatible(r, p, key):
    if (
        r.category not in p.categories
        or r.vehicle not in p.classes
        or r.gross > p.gross
        or (p.height and r.height > p.height)
    ):
        return False
    if p.equipment and r.equipment not in p.equipment:
        return False
    if key == "hold":
        return p.kind == "hold" and p.direction == "both"
    if key == "service":
        if p.kind not in BAYS[r.service] or r.powered and not p.plugged:
            return False
        side = {
            "load": "out",
            "pull": "out",
            "stuff": "out",
            "drop": "in",
            "unload": "in",
            "strip": "in",
        }.get(r.service, "both")
    else:
        if p.kind != ("gate" if key in ("in", "out") else "scale"):
            return False
        side = key.split("_")[-1]
    return p.direction in ("both", side)


def phases(r, minutes):
    y = r.yard
    parts = [("in", y.inbound)]
    if r.weighing in ("in", "pair"):
        parts.append(("weigh_in", y.scale))
    parts.append(("service", minutes))
    if r.weighing in ("out", "pair"):
        parts.append(("weigh_out", y.scale))
    parts.append(("out", y.outbound))
    offset = 0
    for key, n in parts:
        yield key, offset * MINUTE, n * MINUTE
        offset += n + y.transfer


def frequency(r, cutoff):
    samples = list(
        YardVisit.objects.filter(
            yard=r.yard,
            state="done",
            service=r.service,
            vehicle=r.vehicle,
            category=r.category,
            measured__gt=0,
            departed__lte=min(cutoff, timezone.now()),
        )
        .exclude(pk=r.pk)
        .order_by("-departed", "-pk")
        .values_list("measured", flat=True)[:80]
    )
    n = len(samples)
    return n, sorted(samples)[(4 * n - 1) // 5] if n >= 5 else None


def rivals(r):
    ids = [x for x in [r.plate_key, r.trailer_key] if x]
    keys = Q(plate_key__in=ids) | Q(trailer_key__in=ids) | Q(driver_key=r.driver_key)
    if r.box:
        keys |= Q(box=r.box)
    return YardVisit.objects.filter(keys, workspace=r.workspace).exclude(pk=r.pk)


def bounds(stop, offset, length):
    lo, hi = dispatch.allowance(stop)
    return max(lo, stop.end - length) - offset, min(hi - length, stop.work) - offset

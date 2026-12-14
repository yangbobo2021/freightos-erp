# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Produce working copies with shipment-scoped allocations from the live routing records."""

from ..boards.base import group, table
from ..boards.forms import pair
from .common import ACTIVE, Amount, lane, local_time

FOOTER = "内部核对件，签发以承运人或获授权代理为准。|Working copy for reconciliation. Issuance is subject to the carrier or authorized agent."


def sheet(title, code, *sections):
    return {
        "title": pair(title),
        "code": code,
        "sections": list(sections),
        "footer": pair(FOOTER),
    }


def routing(r):
    c = r.consol
    return group(
        "运输信息|Routing",
        [
            ("主运单|MAWB", r.waybill.code),
            ("承运人|Carrier", c.carrier),
            ("机场|Airports", lane(c.origin, c.destination)),
            ("服务|Product", r.product),
            ("起运代理|Origin agent", r.origin_agent),
            ("目的代理|Destination agent", r.destination_agent),
            ("预报|Pre-alert", r.prealert),
            ("业务单号|File", r.number),
        ],
    )


def manifest(houses):
    return table(
        "货物舱单|Cargo manifest",
        (
            "运单|Waybill",
            "件数|Pieces",
            "毛重 kg|Gross kg",
            "体积 m³|Cube",
            "品名|Description",
            "发货人|Shipper",
            "收货人|Consignee",
        ),
        [
            [
                h.label,
                h.pieces,
                str(h.weight),
                str(h.volume),
                h.shipment.goods,
                h.shipment.shipper,
                h.shipment.consignee,
            ]
            for h in houses
        ],
    )


def consignment(h):
    j = h.shipment
    return group(
        "托运信息|Consignment",
        [
            ("单票|Shipment", j.number),
            ("客户参考号|Reference", j.reference),
            ("发货人|Shipper", j.shipper),
            ("收货人|Consignee", j.consignee),
            ("运单|Waybill", h.label),
            ("品名|Goods", j.goods),
            ("货量|Cargo", Amount.of(h).show()),
            ("条款|Incoterm", j.incoterm),
        ],
    )


def airport(code, at):
    return f"{code[-3:]} · {local_time(at, code)}"


def itinerary(target, orders, *, house=False):
    # Quantities belong to the booking. Listing them once per sector would double count transfers.
    allocations = (
        {o.pk: o for o in orders}
        if not house
        else {part.booking_id: part for part in target.loads.all() if part.pieces}
    )
    batches, legs = [], []
    confirmed = Amount()
    for o in orders:
        if o.state not in ACTIVE or o.pk not in allocations:
            continue
        batch = Amount.of(allocations[o.pk])
        if o.review:
            status = "航班变动待核|Recheck schedule"
        elif o.state == "requested":
            status = "仅申请|Request only"
        else:
            status = "已确认|Confirmed"
            confirmed += batch
        batches.append([o.number, pair(status), o.confirmation, batch.show()])
        for hop in sorted(o.hops.all(), key=lambda v: v.sequence):
            if not hop.active:
                continue
            f = hop.flight
            legs.append(
                [
                    o.number,
                    f.code,
                    f.carrier,
                    airport(f.origin, f.depart),
                    airport(f.destination, f.arrive),
                    pair(status),
                ]
            )
    rest = Amount.of(target) - confirmed
    result = [
        group(
            "舱位确认|Booking coverage",
            [
                ("已确认货量|Confirmed freight", confirmed.show()),
                ("待确认或核对|Unconfirmed or under review", rest.show()),
            ],
        )
    ]
    if batches:
        result.append(
            table(
                "本单分批|Allocations for this waybill",
                (
                    "订舱号|Booking",
                    "状态|Status",
                    "承运回执|Confirmation",
                    "本单货量|Freight on this waybill",
                ),
                batches,
            )
        )
        result.append(
            table(
                "航段计划 · 机场当地时间|Planned sectors · airport local time",
                (
                    "订舱号|Booking",
                    "航班|Flight",
                    "承运人|Carrier",
                    "起飞|Departure",
                    "到达|Arrival",
                    "状态|Status",
                ),
                legs,
            )
        )
    return result


def waybill(r, houses, orders, house=None):
    if house:
        return sheet(
            "分运单核对件|House air waybill",
            house.label,
            routing(r),
            consignment(house),
            *itinerary(house, orders, house=True),
        )
    detail = (
        consignment(houses[0])
        if len(houses) == 1 and houses[0].shipment.direct
        else manifest(houses)
    )
    return sheet(
        "主运单核对件|Master air waybill",
        r.waybill.code,
        routing(r),
        group(
            "汇总|Cargo",
            [
                ("合计|Total", Amount.of(r).show()),
                ("件数|Pieces", r.pieces),
                ("操作备注|Remarks", r.instructions),
            ],
        ),
        detail,
        *itinerary(r, orders),
    )


def papers(r, houses, orders):
    docs = [
        waybill(r, houses, orders),
        sheet(
            "空运舱单|Air manifest",
            r.waybill.code,
            routing(r),
            manifest(houses),
            *itinerary(r, orders),
        ),
    ]
    lookup = {o.pk: o for o in orders}
    for h in houses:
        j = h.shipment
        if not j.direct:
            relevant = sorted(
                (
                    lookup[p.booking_id]
                    for p in h.loads.all()
                    if p.booking_id in lookup and p.pieces
                ),
                key=lambda o: o.pk,
            )
            docs.append(waybill(r, houses, relevant, h))
        label = sheet("货物标签|Piece labels", h.label)
        label["marks"] = {
            "master": r.waybill.code,
            "house": h.label if not j.direct else "",
            "from": r.consol.origin[-3:],
            "to": r.consol.destination[-3:],
            "pieces": h.pieces,
            "ref": j.number,
        }
        docs.append(label)
    return docs

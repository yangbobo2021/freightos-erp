# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Generate internal transport copies from the same locked shipment and custody records."""

from ..boards.base import group, table
from ..boards.forms import pair
from .common import Amount, lane


def papers(r, houses, orders):
    c = r.consol
    common = group(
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
    manifest = table(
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
    allocations = table(
        "舱位与航段|Booked sectors",
        ("订舱号|Order", "承运回执|Confirmation", "航班|Flights", "件重体积|Freight"),
        [
            [
                o.number,
                o.confirmation,
                " → ".join(
                    h.flight.code
                    for h in sorted(o.hops.all(), key=lambda x: x.sequence)
                    if h.active
                ),
                Amount.of(o).show(),
            ]
            for o in orders
            if o.state in ("confirmed", "travelling", "arrived")
        ],
    )

    def sheet(title, code, sections):
        return {
            "title": pair(title),
            "code": code,
            "sections": sections,
            "footer": pair(
                "内部核对件，签发以承运人或获授权代理为准。|Working copy for reconciliation. Issuance is subject to the carrier or authorized agent."
            ),
        }

    master = sheet(
        "主运单核对件|Master air waybill",
        r.waybill.code,
        [
            common,
            group(
                "汇总|Cargo",
                [
                    ("合计|Total", Amount.of(r).show()),
                    ("件数|Pieces", r.pieces),
                    ("操作备注|Remarks", r.instructions),
                ],
            ),
            manifest,
        ],
    )
    docs = [master, sheet("空运舱单|Air manifest", r.waybill.code, [common, manifest, allocations])]
    for h in houses:
        j = h.shipment
        individual = group(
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
        if not j.direct:
            docs.append(sheet("分运单核对件|House air waybill", h.label, [common, individual]))
        label = sheet("货物标签|Piece labels", h.label, [])
        label["marks"] = {
            "master": r.waybill.code,
            "house": h.label if not j.direct else "",
            "from": c.origin[-3:],
            "to": c.destination[-3:],
            "pieces": h.pieces,
            "ref": j.number,
        }
        docs.append(label)
    return docs

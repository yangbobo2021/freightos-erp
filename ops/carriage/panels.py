# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..boards.base import external, group, label, note, page, stamp, table
from ..boards.forms import pair
from ..boards.freight import CATEGORIES, MODES, lane
from .models import FINAL
from .plans import PURPOSE
from .prices import sections as price_sections
from .service import EVENTS, ISSUES, STATES, unbooked


def scope(r):
    b = r.basis
    return [
        group(
            "承运与交接|Carriage and handover",
            [
                ("承运人|Carrier", r.carrier),
                ("阶段|Purpose", label(PURPOSE[r.purpose])),
                ("方式|Mode", label(MODES[r.mode])),
                ("服务|Service", r.service),
                ("取货地址|Collection", r.collect),
                ("交货地址|Delivery", r.deliver),
                ("最早取货|Ready", stamp(r.ready_at)),
                ("最晚取货|Collect by", stamp(r.collect_by)),
                ("交付截止|Deliver by", stamp(r.due_at)),
                ("联络方式|Handover contact", r.contact),
            ],
        ),
        group(
            "货物与要求|Cargo and instructions",
            [
                ("品名|Goods", b["goods"]),
                ("货类|Category", label(CATEGORIES[b["category"]])),
                ("件数|Pieces", b["packages"]),
                ("毛重 kg|Gross kg", b["weight"]),
                ("体积 m³|Volume m³", b["volume"]),
                ("交接要求|Instructions", r.instructions),
            ],
        ),
    ]


def copies(r, events):
    if r.state in ("declined", "void"):
        return []
    out = [
        dict(
            title=pair("运输委托书|Transport instructions"),
            code=r.number,
            sections=scope(r),
            footer=pair(
                "请核对装运资料，并回传确认号、交接异常和签收凭据。|Confirm the instructions and return the tracking reference, any exceptions and proof of delivery."
            ),
        )
    ]
    if r.received:
        out.append(
            dict(
                title=pair("签收记录|Handover receipts"),
                code=r.number,
                sections=[
                    group(
                        "运输|Carriage",
                        [
                            ("承运人|Carrier", r.carrier),
                            ("跟踪号|Tracking", r.tracking),
                            ("交货地址|Delivery site", r.deliver),
                            ("实收件数|Received", f"{r.received} / {r.basis['packages']}"),
                        ],
                    ),
                    table(
                        "分次签收|Dated receipts",
                        ["时间|Time", "签收人|Signed by", "凭单|Receipt", "件数|Pieces"],
                        [
                            [stamp(e.at), e.person, e.receipt, e.pieces]
                            for e in events
                            if e.action == "receive"
                        ],
                    ),
                ],
                footer=pair(
                    "签收记录汇总，请与原始凭单一并核对。|Check these recorded receipts against the originals."
                ),
            )
        )
    return out


def display(board, r):
    j = r.shipment
    events = list(r.history.select_related("actor__user"))
    notes = []
    if r.state == "hold":
        notes.append(
            note(
                "外包交接已暂停，请核实异常处理结果。|Handover on hold. Verify the resolution before continuing.",
                "warning",
            )
        )
    if r.state not in FINAL and timezone.now() > (r.forecast if r.collected_at else r.collect_by):
        notes.append(
            note(
                "已超过当前交接时限，请联系承运人核实。|Handover overdue. Check with the carrier.",
                "warning",
            )
        )
    if unbooked(r):
        notes.append(
            note(
                "请由操作核对直运单据，或在单票关联现有集运。|Have operations verify the waybill or link the job to an existing master.",
                "info",
                f"/shipments/{j.pk}",
            )
        )
    if r.state in ("void", "declined"):
        notes.append(
            note(
                "本次委托已终止，可重新安排。|Order ended. Arrange a replacement if needed.",
                "info",
                f"/work/carrier-orders?shipment={j.pk}",
            )
        )
    context = group(
        "履约记录|Performance",
        [
            ("单票|Job", external(j, "shipments", hint=lane(j))),
            ("分段|Leg", r.leg.sequence if r.leg_id else ""),
            ("委托接收方|Sent to", r.sent_to),
            ("跟踪号|Tracking", r.tracking),
            (
                "主单|Master",
                external(j.consol, "consols", hint=j.consol.mbl) if j.consol_id else "",
            ),
            ("异常|Issue", label(ISSUES[r.incident], "warning") if r.incident else ""),
            ("实际取货|Collected", stamp(r.collected_at)),
            ("预计交付|Forecast", stamp(r.forecast)),
            ("实际交付|Delivered", stamp(r.received_at)),
            ("异常次数|Exceptions", r.issues),
        ],
    )
    history = table(
        "交接记录|Activity",
        [
            "实际时间|Time",
            "事件|Event",
            "交接方|Party",
            "凭单|Receipt",
            "件数|Pieces",
            "情况|Issue",
            "更新预计|Revised ETA",
            "依据|Evidence",
            "经办|Operator",
        ],
        [
            [
                stamp(e.at),
                label(EVENTS[e.action]),
                e.person,
                e.receipt,
                e.pieces or "",
                label(ISSUES[e.incident]) if e.incident else "",
                stamp(e.forecast),
                e.evidence,
                e.actor.user.first_name or e.actor.user.username,
            ]
            for e in reversed(events)
        ],
    )
    extra = dict(
        state=r.state,
        purpose=r.purpose,
        leg=r.leg_id,
        shipment=r.shipment_id,
        received=r.received,
        forecast=r.forecast,
        issues=r.issues,
    )
    return page(
        context,
        *scope(r),
        *price_sections(board, r, notes, extra),
        history,
        notes=notes,
        prints=copies(r, events),
        extra=extra,
        metrics=[
            ("委托件数|Expected", r.basis["packages"]),
            ("累计实收|Received", r.received),
            ("待收件数|Remaining", r.basis["packages"] - r.received),
        ],
    )


def facts(job):
    from .guards import active

    rows = list(active(job).select_related("leg"))

    def sequence(r):
        if r.leg_id:
            return r.leg.sequence
        return {"first": 0, "main": 1, "last": 101}[r.purpose]

    return [
        dict(
            id=r.pk,
            number=r.number,
            purpose=r.purpose,
            kind=pair(PURPOSE[r.purpose]),
            leg=r.leg_id,
            mode=r.mode,
            sequence=sequence(r),
            carrier=r.carrier,
            tracking=r.tracking,
            state=r.state,
            status=pair(STATES[r.state]),
            due=r.received_at or (r.forecast if r.collected_at else r.collect_by),
            received=r.received,
            packages=r.basis["packages"],
        )
        for r in sorted(rows, key=sequence)
    ]

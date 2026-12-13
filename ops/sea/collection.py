# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Terminal exit, custody at another site and delivery to a consignee are separate facts."""

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .. import operator_hooks as optional
from ..billing import exposure
from ..boards.base import external, group, label, link, stamp, table
from ..boards.duties import request_action, resolve_action
from ..boards.forms import instant, proof, text
from ..boards.freight import ensure
from ..localization import message as localized
from ..models import Milestone, Stage
from ..movement import Direction
from .bill_control import require_papers
from .instructions import BILL_PATH, existing
from .loads import active, event, last
from .weighing import path

DESTINATION = {
    Direction.IMPORT: Stage.CLEARED,
    Direction.CROSS: Stage.RELEASED,
    Direction.TRANSIT: Stage.RELEASED,
}
TRANSFER = [
    text("authority", "监管移交授权及编号|Transfer authority and reference", 240),
    instant("approved", "外部授权时间|Authorization time"),
    text("facility", "核准接收场所|Authorized facility", 120),
    text("custodian", "接收保管方|Custodian", 180),
]
FOLLOW = "transfer-receipt"


def may_transfer(u):
    return u.state == "landed" and u.booking.consol.direction in DESTINATION


def controlled(u):
    out = last(u, "out")
    return out if out and out.detail.get("controlled") else None


def pending(u):
    return u.state == "out" and controlled(u) is not None and last(u, "custody") is None


def check_exit(u, jobs, d, *, transfer):
    at = d["at"]
    day = timezone.localdate(at)
    ensure(jobs, "请核对本单元的货物。")
    require_papers(u.booking, kind="unit", at=at)
    if transfer:
        ensure(may_transfer(u), "请核对业务方向及转场依据。")
        ensure(d["approved"] <= at, "监管移交授权晚于实际出场时间。")
    for j in jobs:
        ensure(
            j.milestones.filter(stage=Stage.ARRIVED, occurred_on__lte=day).exists(),
            localized("{0} · 请先核对到达事件。", j.number),
        )
        target = DESTINATION.get(j.direction)
        if target and not transfer:
            ensure(
                j.milestones.filter(stage=target, occurred_on__lte=day).exists(),
                localized("{0} · 请先核对目的地放行凭证和日期。", j.number),
            )
        # For consolidated deliveries the house is checked at individual handover.
        if u.booking.service == "fcl" and not transfer:
            require_papers(u.booking, j, kind="collection", at=at)
        optional.customs_release(j, at=at)
    exposure.guard(u.workspace, jobs, "release")
    details = dict(controlled=transfer)
    if transfer:
        details.update(
            approved=d["approved"].isoformat(),
            authority=d["authority"],
            facility=d["facility"],
            custodian=d["custodian"],
        )
    return details


def follow_up(board, u):
    request_action(board.req, path(u), FOLLOW, f"核对监管转场接收 · {u.code}", u.booking.number)


def receipt_fields(u):
    info = controlled(u).detail
    return [
        text("station", "实际接收场所|Receiving facility", 120, default=info["facility"]),
        text("custodian", "实际保管方|Receiving custodian", 180, default=info["custodian"]),
        text("signed_by", "接收人|Received by", 150),
        instant("at", "实际接收时间|Received at"),
        proof("场所接收凭据|Receipt"),
    ]


def receive(board, u, d):
    transfer = controlled(u)
    ensure(transfer and pending(u), "请核对待签收的转场记录。")
    for name, key in (("station", "facility"), ("custodian", "custodian")):
        ensure(
            d[name].casefold() == transfer.detail[key].casefold(),
            "实际场所或保管方与授权不一致，请核实。",
        )
    event(
        board,
        u,
        "custody",
        d["at"],
        d["evidence"],
        d["station"],
        transfer=transfer.pk,
        custodian=d["custodian"],
        signed_by=d["signed_by"],
    )
    resolve_action(board.req, path(u), FOLLOW, d["evidence"])


def verify_delivery(u, day):
    if not controlled(u):
        return
    receipt = last(u, "custody")
    ensure(
        receipt and (not day or timezone.localdate(receipt.at) <= day),
        localized("{0} · 请先核对监管转场接收凭据及时间。", u.code),
    )


def receipt_section(u):
    if u.state not in ("out", "stripped", "returned"):
        return None
    transfer = controlled(u)
    if not transfer:
        return None
    d = transfer.detail
    receipt = last(u, "custody")
    return group(
        "受监管转场 · 仅保管|Controlled transfer · custody only",
        [
            ("外部授权|Authority", d["authority"]),
            ("授权时间|Authorized", stamp(parse_datetime(d["approved"]))),
            ("核准场所|Facility", d["facility"]),
            ("接收保管方|Custodian", d["custodian"]),
            ("提离|Gate out", stamp(transfer.at)),
            ("接收|Received", stamp(receipt.at) if receipt else label("待核对|Pending", "warning")),
            ("接收人|Signed by", receipt.detail["signed_by"] if receipt else ""),
            ("接收凭据|Receipt", receipt.evidence if receipt else ""),
        ],
    )


def reference(b):
    if not b:
        return label("未制单|Missing")
    return link(b, BILL_PATH, "reference", b.delivery_order)


def readiness(u):
    if u.state not in ("landed", "out"):
        return None
    parts = {row.part_id: row.part for row in active(u)}
    jobs = [p.shipment for p in parts.values()]
    states = exposure.evaluate(u.workspace, jobs)
    recorded = {j.pk: {} for j in jobs}
    for job_id, stage, date in Milestone.objects.filter(
        workspace=u.workspace, shipment_id__in=recorded
    ).values_list("shipment_id", "stage", "occurred_on"):
        recorded[job_id][stage] = date
    docs = existing(u.booking)
    main = docs.get("master")
    rows = []
    for p in parts.values():
        j = p.shipment
        dates = recorded[j.pk]
        target = DESTINATION.get(j.direction)
        house = docs.get(str(p.pk))
        pending = label("待核|Pending", "warning")
        empty = label("不适用|N/A")
        rows.append(
            [
                external(j, "shipments"),
                dates.get(Stage.ARRIVED, pending),
                dates.get(target, pending) if target else empty,
                reference(main),
                stamp(main.valid_until) if main and main.state == "released" else pending,
                empty if j.direct else reference(house),
                empty
                if j.direct
                else (stamp(house.valid_until) if house and house.state == "released" else pending),
                label("待内部复核|Review required", "warning")
                if exposure.stopped(states[j.pk], "release")
                else label("无当前限制|No current hold"),
            ]
        )
    return table(
        "交接条件 · 操作时重新核验|Handover checks · revalidated on posting",
        [
            "单票|Job",
            "到港日|Arrival",
            "目的地放行日|Destination release",
            "主单|Master",
            "主单提货截止|Master order expiry",
            "分单|House",
            "分单交付截止|House order expiry",
            "内部限制|Internal hold",
        ],
        rows,
    )

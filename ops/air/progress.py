# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Derive only uninterrupted shipment progress with complete air records.

A sector record may predate the file. We require a verified booking date,
and do not treat hand-over at the airport as final delivery.
"""

from datetime import date

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import Conflict, record_event
from ..boards.base import cell, external, label, option, suggestions, table
from ..boards.forms import choice, day
from ..boards.freight import canonical_digest
from ..models import Stage
from ..movement import itinerary, next_step
from ..planning import seal, unseal
from .common import CONFIRMED, Amount, demand
from .planner import active_hops

NAMES = {
    Stage.BOOKED: "确认订舱|Booking confirmed",
    Stage.LOADED: "全量收运|Fully accepted",
    Stage.DEPARTED: "全量启运|All departed",
    Stage.ARRIVED: "全量到达|All arrived",
}
STOP = {
    Stage.CLEARED: "凭放行依据办理清关|Record customs clearance separately",
    Stage.RELEASED: "核实目的地放行|Verify destination release",
    Stage.DELIVERED: "核实放货及签收|Check release and delivery",
    Stage.CLOSED: "核对结案条件|Check closure requirements",
}
MISSING = {
    Stage.BOOKED: "请填写已核实的订舱确认日|Enter the verified booking date",
    Stage.LOADED: "等待全部批次收运|Awaiting acceptance",
    Stage.DEPARTED: "等待全部批次起飞|Awaiting uplift",
    Stage.ARRIVED: "等待全部末段到货交接|Awaiting final handovers",
}


def fields(file):
    houses = file.houses.select_related("shipment").order_by("id")
    options = {"all": "全部运单|All waybills"}
    options.update({str(h.pk): f"{h.label} · {h.shipment.number}" for h in houses})
    result = [choice("house", "范围|Waybills", options, default="all")]
    if any(h.shipment.stage == Stage.DRAFT for h in houses):
        result.append(
            day(
                "booked_on",
                "实际订舱确认日|Booking confirmed on",
                False,
                hint="仅用于未登记订舱节点的单票。日期不同请逐单核对，留空跳过。|Only used where a booking milestone is missing. If dates differ, select one house. Leave blank to skip.",
            )
        )
    return result


def first_status(house):
    job = house.shipment
    target = next_step(job)
    if target not in NAMES:
        return STOP.get(target, "已结束|Finished")
    loads = [r for r in house.loads.all() if r.pieces and r.booking.state in CONFIRMED]
    if any(row.booking.review for row in loads):
        return "核对航班变更|Review schedule changes"
    if Amount.total(loads) != Amount.of(house):
        return "等待全量订妥|Awaiting all bookings"
    return NAMES[target]


def sources(house):
    loads = sorted(
        (r for r in house.loads.all() if r.pieces and r.booking.state in CONFIRMED),
        key=lambda r: r.pk,
    )
    sources = [(r, r.booking, active_hops(r.booking)) for r in loads]
    if not loads or Amount.total(loads) != Amount.of(house):
        return [], "等待全部舱位确认|Awaiting all bookings"
    if any(b.review or not hops or not b.confirmation for _, b, hops in sources):
        return [], "请先核对订舱变更和回执|Check bookings and receipts"
    return sources, ""


def facts(entries, stage, booked):
    details = []
    for load, booking, hops in entries:
        hop = hops[-1] if stage == Stage.ARRIVED else hops[0]
        if stage == Stage.BOOKED:
            at, proof = booked, booking.confirmation
        elif stage == Stage.LOADED:
            at, proof = hop.accepted, hop.acceptance
        elif stage == Stage.DEPARTED:
            at, proof = hop.depart, hop.lift
        else:
            at, proof = hop.arrive, hop.receipt
            if hop.state != "completed" or not hop.resolution:
                return []
        if not at or not proof:
            return []
        details.append(
            dict(
                load=load.pk,
                booking=booking.number,
                batch=booking.pk,
                hop=hop.pk,
                flight=hop.flight.code,
                day=at if stage == Stage.BOOKED else timezone.localdate(at),
                at=at,
                evidence=proof,
                signoff=hop.resolution if stage == Stage.ARRIVED else "",
            )
        )
    return details


def proposed(h, role, booked):
    from ..transport import stage_roles

    job = h.shipment
    ordered = itinerary(job.direction)
    if job.stage not in ordered:
        return [], "已结束|Finished"
    entries, reason = sources(h)
    if reason:
        return [], reason
    last = max((m.occurred_on for m in job.milestones.all()), default=date.min)
    outcomes = []
    for stage in ordered[ordered.index(job.stage) + 1 :]:
        if stage not in NAMES:
            return outcomes, STOP[stage]
        if role not in stage_roles(stage):
            return outcomes, "等待有权岗位登记|Requires another role"
        refs = facts(entries, stage, booked)
        if not refs:
            return outcomes, MISSING[stage]
        on = max(r["day"] for r in refs)
        if stage == Stage.BOOKED and all(hops[0].accepted for _, _, hops in entries):
            received = max(timezone.localdate(hops[0].accepted) for _, _, hops in entries)
            if on > received:
                return [], "订妥日期晚于整票收运，请核对|Booking later than acceptance"
        if not last <= on <= timezone.localdate():
            return outcomes, "请核对节点日期顺序|Check dates against previous entries"
        outcomes.append(dict(stage=stage, day=on, proof=refs))
        last = on
    return outcomes, ""


def derive(file, scope, role, booked):
    rows = file.houses.select_related("shipment__consol").order_by("id")
    if scope != "all":
        rows = rows.filter(pk=scope)
    rows = rows.prefetch_related("loads__booking__hops__flight", "shipment__milestones")
    result = []
    for h in rows:
        steps, reason = proposed(h, role, booked)
        versions = [
            (
                r.pk,
                r.version,
                r.booking.pk,
                r.booking.version,
                [
                    (hop.pk, hop.version, hop.flight_id, hop.flight.version)
                    for hop in active_hops(r.booking)
                ],
            )
            for r in sorted(h.loads.all(), key=lambda x: x.pk)
        ]
        result.append((h, steps, reason, versions))
    digest = canonical_digest(
        file.pk,
        file.version,
        role,
        [
            (h.pk, h.version, h.shipment_id, h.shipment.version, moves, reason, versions)
            for h, moves, reason, versions in result
        ],
    )
    return result, digest


def preview(board, file, data):
    booked = data.get("booked_on")
    demand(not booked or booked <= timezone.localdate(), "确认日期不能在未来。")
    rows, digest = derive(file, data["house"], board.req.member.role, booked)
    total = sum(len(steps) for _, steps, _, _ in rows)
    selected = sum(bool(steps) for _, steps, _, _ in rows)
    count = len(rows)
    reasons = table(
        "逐票后续工作|Next steps",
        ["运单|Waybill", "单票|Shipment", "本次节点|Stages", "待办|Next"],
        [
            [h.label, external(h.shipment, "shipments"), len(steps), label(reason)]
            for h, steps, reason, _ in rows
        ],
    )
    if not total:
        return suggestions(
            "",
            [
                option(
                    "暂无可登记的节点|No milestones ready",
                    "请在单票或订舱记录核实待办。|Verify remaining work on the shipment or booking.",
                    {},
                    [reasons],
                )
            ],
            "未变更单票。|No changes.",
        )
    token = seal(
        board,
        file,
        "air-progress",
        {
            "house": data["house"],
            "booked_on": str(booked) if booked else "",
            "digest": digest,
        },
    )
    schedule = table(
        "本次整票节点|Shipment milestones",
        [
            "运单|Waybill",
            "节点|Milestone",
            "日期|Date",
            "订舱|Booking",
            "航班|Flight",
            "凭据|Evidence",
            "交接|Sign-off",
        ],
        [
            [
                h.label,
                label(NAMES[m["stage"]]),
                str(m["day"]),
                link_ref(p),
                p["flight"],
                p["evidence"],
                p["signoff"],
            ]
            for h, steps, _, _ in rows
            for m in steps
            for p in m["proof"]
        ],
    )
    return suggestions(
        "post-progress",
        [
            option(
                f"更新 {selected} / {count} 票 · {total} 个节点|Update {selected} of {count} jobs · {total} milestones",
                "只登记下表列出的节点。提交时再次检查单票条件，任何一票失败将全部撤回。|Only listed milestones will be posted. All shipments must pass final checks.",
                {"snapshot": token},
                [schedule, reasons],
            )
        ],
        f"按工作空间日期核对 · {timezone.get_current_timezone_name()}|Workspace dates · {timezone.get_current_timezone_name()}",
    )


def link_ref(ref):
    return cell(ref["booking"], f"/work/air-bookings/{ref['batch']}")


def apply(board, file, data):
    from ..transport import record_stage

    saved = unseal(board, file, "air-progress", data["snapshot"])
    booked = date.fromisoformat(saved["booked_on"]) if saved["booked_on"] else None
    rows, digest = derive(file, saved["house"], board.req.member.role, booked)
    if digest != saved["digest"]:
        raise Conflict("单票、运单或航班已变化，请重新核对节点。")
    for h, steps, _, _ in rows:
        for m in steps:
            refs = m["proof"]
            first = refs[0]
            extra = f" (+{len(refs) - 1})" if len(refs) > 1 else ""
            evidence = (
                f"{file.number} · {h.label} · {first['booking']}{extra} · {first['evidence']}"
            )
            try:
                event = record_stage(board.req, h.shipment, m["stage"], m["day"], evidence[:400])
            except ValidationError as error:
                raise ValidationError({h.shipment.number: error.detail}) from error
            record_event(
                board.req,
                event,
                "air_progress",
                h.shipment.number,
                stage=m["stage"],
                file=file.pk,
                house=h.pk,
                sources=refs,
                evidence=data["evidence"],
            )

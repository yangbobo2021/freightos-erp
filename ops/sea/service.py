# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Keep released requests, shipment placements and actual carrier responses distinct."""

from django.utils import timezone

from ..access import Conflict, record_event, revise
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..models import Milestone, Stage
from .models import CarrierRequest
from .planning import EXCEPTIONS, condition, current, measure, total

BOOKING = {
    "draft": "预配中|Planning",
    "requested": "待回执|Requested",
    "change": "待补正|Update required",
    "confirmed": "已确认|Confirmed",
    "rejected": "已拒绝|Rejected",
    "cancelling": "撤销待复|Cancellation pending",
    "cancelled": "已取消|Cancelled",
    "moving": "运输中|Moving",
    "received": "已到齐|Received",
    "closed": "已结案|Closed",
}
RELATION = {
    "carrier": "向承运人订舱|Direct to carrier",
    "outbound": "向同行订舱|Co-load out",
    "inbound": "接受同行委托|Co-load in",
    "agent": "代理协作|Agent",
}
SERVICE = {
    "fcl": "整箱 FCL|Full container",
    "lcl": "拼箱 LCL|Consolidated",
    "loose": "非集装箱|Non-containerized",
}
REPLY = {
    "pending": "待回执|Pending",
    "accept": "接受|Confirmed",
    "change": "补正|Update required",
    "reject": "拒绝|Rejected",
}
CHANNELS = {
    "unknown": "未知|Unknown",
    "manual": "人工邮件或电话|Email or phone",
    "portal": "人工平台操作|Manual portal",
    "exchange": "外部自动交换（凭据）|External automation (attested)",
}
REQUEST = {"book": "订舱|Booking", "amend": "变更|Amendment", "cancel": "取消|Cancellation"}
DEVIATION = "sea-change"
AWAITING = "sea-response"


def path(b):
    return f"/work/ocean-bookings/{b.pk}"


def booking_data(r):
    c = r.consol
    parts = current(r)
    rows = [p.shipment for p in parts]
    return {
        "carrier": c.carrier,
        "voyage": c.voyage,
        "vessel": c.vessel,
        "origin": c.origin,
        "destination": c.destination,
        "etd": str(c.etd),
        "eta": str(c.eta),
        "cutoff": str(c.cutoff) if c.cutoff else "",
        "category": r.category,
        "equipment": r.equipment,
        "quantity": r.slots,
        "service": r.service,
        **({"master": c.mbl, "reference": r.carrier_ref} if r.partner_space else {}),
        "capacity": None if r.partner_space else [str(r.max_weight), str(r.max_volume)],
        "shipper": r.shipper,
        "consignee": r.consignee,
        "total": total(rows).payload(),
        "parts": [
            {
                "shipment": j.pk,
                "number": j.number,
                "customer": j.customer_id,
                "goods": j.goods,
                "ready": str(j.ready_on) if j.ready_on else "",
                "direct": j.direct,
                "mode": j.mode,
                "equipment": j.equipment,
                "quantity": j.quantity,
                **measure(j).payload(),
            }
            for j in rows
        ],
    }


def require_fit(r, variance=""):
    parts = current(r)
    jobs = [e.shipment for e in parts]
    ensure(jobs, "订舱须包含至少一票。")
    ensure(
        len(jobs) == r.consol.shipments.exclude(stage=Stage.CANCELLED).count(),
        "请核对本集运已关联的所有单票。",
    )
    if r.partner_space:
        ensure(r.partner.active and all(j.customer.active for j in jobs), "请核对代理及委托客户。")
        ensure(all(j.booking == r.carrier_ref for j in jobs), "代理确认号与单票不符。")
        return parts
    ensure(total(jobs).fits(r), "当前总量超过本批舱位。")
    ensure(not r.partner_id or r.partner.active, "代理或同行已停用。")
    for j in jobs:
        issue = condition(r, j)
        ensure(
            not issue or issue in EXCEPTIONS and variance,
            "请检查客户、线路、承运人、截点、交期、件重体和例外说明。",
        )
    return parts


def detach(req, p, reason, at=None):
    j = p.shipment
    ensure(j.stage in (Stage.DRAFT, Stage.BOOKED), "已作业的单票不可直接释放。")
    if j.stage == Stage.BOOKED:
        when = timezone.localdate(at or timezone.now())
        ensure(not j.milestones.filter(occurred_on__gt=when).exists(), "撤销时间早于订舱记录。")
        Milestone.objects.create(
            workspace=req.workspace,
            shipment=j,
            stage=Stage.DRAFT,
            evidence=reason,
            actor=req.member,
            occurred_on=when,
        )
    revise(j, consol=None if p.linked else j.consol, stage=Stage.DRAFT, booking=p.previous_ref)
    revise(p, active=False)
    record_event(req, j, "release_booking", reference=p.booking.number, reason=reason)


def open_request(board, r, d, cancel=False):
    kind = "cancel" if cancel else ("amend" if r.revision else "book")
    at = d["at"]
    ensure(at <= timezone.now(), "申请时间不能在未来。")
    if r.requests.filter(reply_time__gt=at).exists():
        ensure(False, "本次申请早于上一回执。")
    if cancel:
        from ..liner.space import forwarding_guard

        forwarding_guard(r, "cancel")
        ensure(not r.bills.exclude(state="void").exists(), "运输单据已制单，请先处理单据。")
        ensure(not r.units.exclude(state="void").exists(), "请先处理实际装载单元。")
        ensure(
            all(p.shipment.stage in (Stage.DRAFT, Stage.BOOKED) for p in current(r)),
            "已有实际作业，不能直接撤销。",
        )
    else:
        from ..billing.exposure import guard

        guard(board.ws, [p.shipment for p in current(r)], "booking")
        require_fit(r, d["variance"])
        ensure(
            timezone.localdate(at) <= (r.consol.cutoff or r.consol.etd) or d["variance"],
            "超过截点请提供授权及例外说明。",
        )
    v = board.add(
        CarrierRequest,
        booking=r,
        kind=kind,
        seq=r.revision + 1,
        actor=board.req.member,
        at=at,
        evidence=d["evidence"],
        snapshot=booking_data(r),
        submitted_via=d["via"],
    )
    revise(r, revision=v.seq, state="cancelling" if cancel else "requested")
    resolve_action(board.req, path(r), DEVIATION, "已修订并重新提交")
    request_action(
        board.req,
        path(r),
        AWAITING,
        f"核对订舱回执 · {r.number}",
        r.consol.carrier,
        owner=board.req.member,
        due=r.consol.cutoff or r.consol.etd,
        urgent=False,
    )
    record_event(
        board.req,
        v,
        "request",
        r.number,
        kind=kind,
        seq=v.seq,
        variance=d.get("variance", ""),
        evidence=v.evidence,
    )


def response(board, r, d):
    v = r.requests.get(reply="pending")
    reply = d["reply"]
    at = d["at"]
    ensure(v.at <= at <= timezone.now(), "回执时间应在申请后且不超过当前时间。")
    cancellation = v.kind == "cancel"
    if cancellation:
        ensure(reply != "change", "取消请求仅可确认或拒绝。")
        status = "cancelled" if reply == "accept" else "confirmed"
    elif reply == "accept":
        ensure(d["reference"], "请提供确认订舱号。")
        if v.snapshot != booking_data(r):
            raise Conflict("船期或货物资料已变更。请登记补正后提交新版本。")
        status = "confirmed"
    elif reply == "reject" and r.carrier_ref:
        status = "change"
    else:
        status = "change" if reply == "change" else "rejected"
    if status in ("cancelled", "rejected"):
        for p in current(r):
            detach(board.req, p, d["evidence"], at)
    if status == "confirmed" and not cancellation:
        for p in current(r):
            revise(p.shipment, booking=d["reference"])
            record_event(
                board.req,
                p.shipment,
                "carrier_confirmation",
                booking=r.number,
                reference=d["reference"],
            )
        r.carrier_ref = d["reference"]
    revise(
        v,
        reply=reply,
        reply_time=at,
        replied_via=d["via"],
        reference=d["reference"],
        response=d["evidence"],
        replied_by=board.req.member,
    )
    record_event(
        board.req,
        v,
        "reply",
        r.number,
        status=status,
        seq=v.seq,
        evidence=d["evidence"],
        carrier=d["reference"],
    )
    revise(r, state=status, response=d["evidence"], responded_at=at)
    resolve_action(board.req, path(r), AWAITING, d["evidence"])
    if status == "change":
        request_action(
            board.req,
            path(r),
            DEVIATION,
            f"补正海运订舱 · {r.number}",
            r.service_ref,
            owner=board.req.member,
        )
    else:
        resolve_action(board.req, path(r), DEVIATION, d["evidence"])


def notice(req, r, change):
    if r.state in ("confirmed", "requested", "cancelling"):
        revise(r)
        request_action(
            req, path(r), DEVIATION, f"复核订舱变更 · {r.number}", change, owner=req.member
        )
        record_event(req, r, "reconcile", source=change)


def agreed(r):
    original = r.requests.filter(reply="accept").exclude(kind="cancel").first()
    if not original and r.partner_space:
        from .advice import original as advice

        return advice(r)
    return original


def changed(r):
    v = agreed(r)
    return bool(v and v.snapshot != booking_data(r))


def reconcile(req, r, evidence):
    old = agreed(r)
    ensure(old and old.at <= timezone.now(), "缺少已确认订舱。")
    require_fit(r, evidence)
    preserve = booking_data(r)
    seq = r.revision + 1
    CarrierRequest.objects.create(
        workspace=req.workspace,
        booking=r,
        kind="amend",
        seq=seq,
        actor=req.member,
        at=timezone.now(),
        evidence=evidence,
        snapshot=preserve,
        submitted_via="verified",
        replied_via="verified",
        reply="accept",
        reply_time=timezone.now(),
        reference=r.carrier_ref,
        response=evidence,
        replied_by=req.member,
    )
    revise(r, revision=seq, response=evidence, responded_at=timezone.now())
    resolve_action(req, path(r), DEVIATION, evidence)


def progress(req, job, stage):
    if job.mode not in ("ocean", "river", "multimodal") or stage not in (
        Stage.DEPARTED,
        Stage.ARRIVED,
        *Stage.concluded(),
    ):
        return
    p = job.sea_parts.filter(active=True).select_related("booking").first()
    if not p:
        return
    r = p.booking
    target = None
    if stage == Stage.DEPARTED and r.state == "confirmed":
        target = "moving"
    if stage == Stage.ARRIVED and all(
        x.shipment.stage
        in (Stage.ARRIVED, Stage.CLEARED, Stage.RELEASED, Stage.DELIVERED, *Stage.concluded())
        for x in current(r)
    ):
        if all(x.shipment.milestones.filter(stage=Stage.ARRIVED).exists() for x in current(r)):
            target = "received"
    if stage in Stage.concluded() and all(
        x.shipment.stage in Stage.concluded() for x in current(r)
    ):
        target = "closed"
    if target:
        revise(r, state=target)
        record_event(req, r, "shipment_status", shipment=job.number, status=target)

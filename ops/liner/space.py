# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal

from django.utils import timezone

from ..access import Conflict, record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import digest, ensure
from ..sea.planning import current as parts
from ..sea.planning import total
from .capacity import LOTS, QUEUED, Capacity
from .models import ACTIVE, OCCUPIED, SlotEvent, SpaceRequest
from .schedule import current

PENDING = "liner-queue"
CHANGES = "liner-change"


def link(r):
    return route(LOTS, r.pk)


def path(lot):
    return f"{lot.origin.port} → {lot.destination.port}"


def check_calls(v, a, b, ready):
    ensure(current(v) and v.principal.active, "航次未开放接单或委托人已停用。")
    ensure(
        a.voyage_id == b.voyage_id == v.pk and a.seq < b.seq and a.port != b.port,
        "请核对本航次的装卸港和顺序。",
    )
    ensure(
        a.state in ("planned", "arrived", "alongside", "operations") and b.state == "planned",
        "挂港已跳过或完成装货。",
    )
    ensure(a.agent.active and b.agent.active, "港口代理已停用。")
    ensure(ready <= (a.cutoff or a.etd), "就绪时间超出截点，请选择其他船期。")


def related(r):
    b = r.booking
    if not b:
        return
    v = r.voyage
    ensure(b.state == "confirmed", "请先核对货代订舱的承运回执。")
    c = b.consol
    ensure(
        c.origin == r.origin.port and c.destination == r.destination.port, "装卸港与关联集运不符。"
    )
    ensure(
        (c.carrier, c.vessel, c.voyage) == (v.line, v.vessel, v.voyage),
        "关联集运的承运人、船舶或航次不符。",
    )
    ensure(
        r.equipment == b.equipment and b.slots <= r.quantity and b.category == r.category,
        "关联订舱的设备、数量或货类不符。",
    )
    ensure(not b.customer_id or r.customer_id == b.customer_id, "委托方与订舱客户不符。")
    summary = total(p.shipment for p in parts(b))
    ensure(
        summary.weight <= Decimal(r.demand["kg"]) and summary.volume <= Decimal(r.demand["cube"]),
        "货代实装合计超出本次舱位申请。",
    )
    if r.bill and c.mbl:
        ensure(r.bill == c.mbl, "船代与货代的主单号不一致。")


def verify_request(r):
    ensure(r.customer.active and r.principal.active, "请核对客户与委托方的在用状态。")
    check_calls(r.voyage, r.origin, r.destination, r.ready)
    related(r)


def check_reference(r, reference):
    if r.booking_id:
        ensure(r.booking.carrier_ref == reference, "承运确认号与关联订舱不符。")
    ensure(
        not r.voyage.lots.filter(state__in=OCCUPIED, reference=reference).exclude(pk=r.pk).exists(),
        "本航次已登记此确认号。",
    )


def evidence(board, r, action, reason, **details):
    board.add(
        SlotEvent,
        lot=r,
        actor=board.req.member,
        action=action,
        state=r.state,
        evidence=reason,
        details=details,
    )
    record_event(board.req, r, action, source=r.source, state=r.state, evidence=reason, **details)


def note_request(board, r, kind, text, details):
    request_action(
        board.req,
        link(r),
        kind,
        f"{text} · {r.number}",
        details,
        owner=board.req.member,
        due=timezone.localdate(r.origin.cutoff or r.origin.etd),
        urgent=kind == CHANGES,
    )


def request(board, v, d, prior=None):
    ensure(
        not v.lots.filter(state__in=ACTIVE, source=d["source"]).exists(), "该委托已在航次内登记。"
    )
    r = SpaceRequest(voyage=v, workspace=board.ws, prior=prior, updated_by=board.req.member, **d)
    verify_request(r)
    if r.booking_id:
        ensure(
            not r.booking.allocations.filter(state__in=ACTIVE).exists(), "货代订舱已有船代申请。"
        )
        ensure(
            not r.booking.units.filter(
                state__in=("aboard", "landed", "out", "stripped", "returned")
            ).exists(),
            "不可为已装船的订舱新增申请。",
        )
    issues = Capacity(v).failures(r)
    r = board.add(
        SpaceRequest, "SR", voyage=v, prior=prior, updated_by=board.req.member, issues=issues, **d
    )
    note_request(board, r, PENDING, "核对舱额与候补", path(r))
    evidence(board, r, "request", r.evidence, shortage=issues, edition=v.edition)
    revise(v)
    return r


def confirm(board, r, ref, proof, bump=True):
    verify_request(r)
    check_reference(r, ref)
    ensure(r.state in QUEUED, "请刷新舱位申请。")
    ensure(not Capacity(r.voyage, r.pk).failures(r), "所经航段舱额不足，请检查分段限额。")
    revise(
        r,
        state="accepted",
        authority=proof,
        reference=ref,
        recheck=False,
        updated_by=board.req.member,
    )
    evidence(board, r, "accept", proof, reference=ref, edition=r.voyage.edition)
    for key in (PENDING, CHANGES):
        resolve_action(board.req, link(r), key, proof)
    if bump:
        revise(r.voyage)


def release(board, r, status, proof):
    ensure(not r.agency_movements.filter(voided="").exists(), "请先处理关联船代凭单。")
    if r.booking_id:
        ensure(
            not r.booking.units.filter(
                state__in=("aboard", "landed", "out", "stripped", "returned")
            ).exists(),
            "关联订舱已有实装上船记录。",
        )
    revise(r, state=status, authority=proof, recheck=False, updated_by=board.req.member)
    evidence(board, r, status, proof)
    for key in (PENDING, CHANGES):
        resolve_action(board.req, link(r), key, proof)
    revise(r.voyage)


def notify_change(board, v, reason):
    for r in v.lots.filter(state__in=(*QUEUED, "accepted", "loaded")).select_related(
        "origin", "destination"
    ):
        revise(r, recheck=True)
        evidence(board, r, "schedule", reason, edition=v.edition)
        note_request(board, r, CHANGES, "复核航次调整", path(r))


def forwarding_guard(b, action):
    from ..product import tracked

    if not tracked(b.workspace, "liner"):
        return
    linked = (
        b.allocations.filter(state__in=ACTIVE)
        .select_related(
            "booking__consol", "voyage", "origin", "destination", "customer", "principal"
        )
        .first()
    )
    if action == "cancel":
        ensure(not linked, "请先处理对应船代舱位申请。")
        return
    if not linked:
        if b.allocations.exists():
            ensure(False, "原船代舱位已释放，请完成重新配舱。")
        return
    ensure(
        linked.state in ("accepted", "loaded") and not linked.recheck,
        "请先确认船代舱位并复核班期。",
    )
    related(linked)
    check_reference(linked, b.carrier_ref)


def queue(v, method):
    from rest_framework.exceptions import ValidationError

    model = Capacity(v)
    idle = []
    choices = []
    for r in model.queue:
        try:
            verify_request(r)
        except ValidationError:
            idle.append(r)
        else:
            choices.append(r)
    plans, exact = model.solutions(choices, method)
    token = digest(v.pk, v.version, method, [(r.pk, r.version) for r in choices], model.snapshot())
    return plans, token, exact, idle


def apply(board, v, d):
    plans, token, _, _ = queue(v, d["method"])
    requested = {int(i["lot"]): i["reference"] for i in d["items"]}
    plan = next(
        (
            rows
            for rows in plans
            if len(rows) == len(d["items"]) and {x.pk for x in rows} == set(requested)
        ),
        None,
    )
    if not plan or digest(token, sorted(requested)) != d["snapshot"]:
        raise Conflict("候补队列或舱额变化，请重新比选。")
    ensure(len(set(requested.values())) == len(plan), "请使用不同的确认号。")
    for r in plan:
        if r.booking_id:
            check_reference(r, requested[r.pk])
        verify_request(r)
        ensure(
            not v.lots.filter(state__in=OCCUPIED, reference=requested[r.pk]).exists(),
            "确认号已占用。",
        )
        revise(
            r,
            state="accepted",
            reference=requested[r.pk],
            authority=d["evidence"],
            updated_by=board.req.member,
            recheck=False,
        )
        evidence(board, r, "accept", d["evidence"], reference=r.reference, edition=v.edition)
        for k in (PENDING, CHANGES):
            resolve_action(board.req, link(r), k, d["evidence"])
    Capacity(v).verify()


def copied(r):
    return {
        k: getattr(r, k)
        for k in (
            "source",
            "customer",
            "principal",
            "kind",
            "category",
            "equipment",
            "quantity",
            "goods",
            "demand",
            "special",
            "priority",
            "ready",
        )
    }


def move(board, r, v, origin, destination, proof):
    ensure(v.pk != r.voyage_id, "请改选其他航次。")
    ensure(
        (origin.port, destination.port) == (r.origin.port, r.destination.port),
        "改配前后需保持同一装卸港。",
    )
    ensure(not r.booking_id, "关联货代订舱请先撤回原舱位并核对新的货代委托。")
    release(board, r, "rolled", proof)
    data = dict(copied(r), origin=origin, destination=destination, evidence=proof, booking=None)
    return request(board, v, data, r)


def guard_job(booking, stage, day):
    from ..product import tracked

    if not tracked(booking.workspace, "liner"):
        return
    from ..models import Stage
    from .tally import pending

    required = {
        Stage.DEPARTED: ("load", "请核实船代装船及离港回执。"),
        Stage.ARRIVED: ("unload", "请先核对船代卸船理货。"),
        Stage.DELIVERED: ("delivery", "请核对船代交接回执。"),
        Stage.CLOSED: ("delivery", "请先处理船代交接和理货差异。"),
    }
    if stage not in required:
        return
    r = booking.allocations.filter(state__in=ACTIVE).select_related("origin", "destination").first()
    if not r:
        return
    event, msg = required[stage]
    t = r.tallies.filter(stage=event).first()
    ensure(t and not r.recheck and not pending(r).exists(), msg)
    at = r.origin.sailed if stage == Stage.DEPARTED else t.at
    ensure(at and (not day or timezone.localdate(at) <= day), msg)

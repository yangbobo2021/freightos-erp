# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Apply signed carrier facts to the job in the same transaction as the handover."""

from django.utils import timezone

from ..access import OPERATIONS, record_event, revise
from ..boards.base import route
from ..boards.duties import live, request_action, resolve_action
from ..boards.freight import ensure
from ..controls.service import guard
from ..freight import handoff
from ..models import Stage
from ..movement import LANE_FIELDS
from ..records import ensure_open
from . import outturn
from .guards import release_for_delivery, start_haul
from .models import FINAL, CarrierEvent

STATES = {
    "ready": "待交单|Ready",
    "sent": "待回执|Awaiting reply",
    "accepted": "已接受|Accepted",
    "moving": "在途|In transit",
    "hold": "异常暂停|On hold",
    "done": "已交接|Handed over",
    "declined": "已拒单|Declined",
    "void": "已撤销|Cancelled",
}
EVENTS = {
    "resize": "更正交付范围|Updated instructions",
    "send": "交付委托|Instructions sent",
    "accept": "确认承运|Accepted",
    "decline": "拒绝承运|Declined",
    "book": "关联运输单据|Transport document",
    "collect": "提货|Collected",
    "receive": "签收|Receipt",
    "issue": "异常|Exception",
    "recover": "恢复|Resolved",
    "void": "撤销|Cancellation",
}
ISSUES = {
    "delay": "延误|Delay",
    "refusal": "拒收|Refusal",
    "short": "短少|Shortage",
    "damage": "残损|Damage",
    "other": "其他|Other",
}
SLUG = "carrier-orders"
DUTY = "carrier-handoff"
TASKS = {
    "ready": "核对交单",
    "sent": "等待承运回执",
    "accepted": "核实承运人提货",
    "moving": "跟进交接签收",
    "hold": "处理运输异常",
}


def follow(board, r, evidence):
    path = route(SLUG, r.pk)
    task = live(board.req, path, DUTY).first()
    if task:
        resolve_action(board.req, path, DUTY, evidence)
    if r.state in FINAL:
        return
    when = r.forecast if r.state in ("moving", "hold") else r.collect_by
    if r.state == "hold":
        when = min(when, timezone.now())
    day = timezone.localdate(when)
    owner = task.owner if task else r.author
    if owner and owner.role not in OPERATIONS and next_action(r) in ("book", "recover"):
        owner = None
    subject = "核对承运单据" if unbooked(r) else TASKS[r.state]
    item = request_action(
        board.req,
        path,
        DUTY,
        f"{r.number} · {subject} · {r.carrier}",
        r.shipment.number,
        owner=owner,
        shipment=r.shipment,
        due=day,
        urgent=r.state == "hold" or when < timezone.now(),
    )
    item.target_at = when
    item.save(update_fields=["target_at"])


def check_time(r, at):
    ensure_open(r.shipment)
    ensure(
        at <= timezone.now() and (not r.last_at or at >= r.last_at),
        "请按业务先后登记已经发生的事实。",
    )


def event(board, r, d, action, state, **changes):
    check_time(r, d["at"])
    if action in ("send", "accept", "collect", "receive"):
        outturn.bind(r, d)
    revise(r, last_at=d["at"], state=state, **changes)
    board.add(
        CarrierEvent,
        order=r,
        actor=board.req.member,
        at=d["at"],
        action=action,
        state=state,
        evidence=d["evidence"],
        person=d.get("person", ""),
        pieces=d.get("pieces"),
        receipt=d.get("receipt", ""),
        incident=d.get("incident", ""),
        forecast=d.get("forecast"),
    )
    from .costs import transition

    transition(board, r, d, action)
    follow(board, r, d["evidence"])


def can_resize(r):
    if r.purpose != "last" or r.state not in ("ready", "sent", "accepted", "moving"):
        return False
    entry = outturn.instructions(r)
    return bool(entry and entry.state == "approved" and not outturn.investigating(r.shipment))


def resize(board, r, d):
    entry = outturn.ready(r.shipment)
    ensure(entry and entry.verified <= d["at"], "更正时间早于交付范围核准。")
    ensure(
        entry.contents["packages"] >= r.received and (r.state == "ready" or d.get("person")),
        "请核对提货状态及承运人回执。",
    )
    old = {k: r.basis.get(k) for k in ("packages", "weight", "volume", "goods", "variance")}
    old.update(
        at=d["at"].isoformat(),
        actor=board.req.user.username,
        instructions=r.instructions,
        evidence=d["evidence"],
    )
    new = r.basis | outturn.assignment(entry) | dict(previous=[*r.basis.get("previous", []), old])
    complete = r.received == new["packages"]
    event(
        board,
        r,
        d,
        "resize",
        "done" if complete else r.state,
        basis=new,
        instructions=d["instructions"],
        received_at=d["at"] if complete else None,
    )
    if complete:
        # The new scope is entirely covered by signed receipts already on file.
        # The amendment acknowledges them. Do not create another receipt.
        from ..transport import record_stage

        record_stage(
            board.req, r.shipment, Stage.DELIVERED, timezone.localdate(d["at"]), d["evidence"]
        )
    record_event(
        board.req,
        entry,
        "resize",
        order=r.number,
        version=entry.edition,
        pieces=new["packages"],
        before=old["packages"],
    )


def book(board, r, d):
    from ..manifest import create_master, join
    from ..transport import record_stage

    j = r.shipment
    check_time(r, d["at"])
    ensure(
        j.stage == Stage.DRAFT and r.purpose == "main" and not j.consol_id,
        "请核对未关联主单的干线委托。",
    )
    day = timezone.localdate(d["at"])
    proof = d["evidence"]
    ensure(not j.hbl or d["hbl"] == j.hbl, "请保留原分单号。")
    ensure(not j.direct or not d["hbl"], "直单不使用分单号。")
    data = {k: getattr(j, k) for k in LANE_FIELDS}
    data.update(
        carrier=r.carrier,
        vessel=d["service"],
        voyage=d["run"],
        mbl=d["waybill"],
        etd=timezone.localdate(r.collect_by).isoformat(),
        eta=timezone.localdate(r.due_at).isoformat(),
    )
    master = create_master(board, data, evidence=proof)
    join(
        board,
        j,
        dict(consol=master.pk, direct=not d["hbl"], hbl=d["hbl"], booking=d["reference"]),
        proof,
    )
    record_stage(board.req, j, Stage.BOOKED, day, proof)
    event(board, r, d, "book", "accepted")


def route_event(board, r, kind, d):
    leg = r.leg
    j = r.shipment
    leg.shipment = j
    handoff(board.req, leg, kind, d["at"], d["evidence"], order=r)
    revise(j)
    record_event(
        board.req,
        j,
        "items",
        resource_name="leg",
        record=leg.pk,
        version=leg.version,
        operation="carrier_" + kind,
        order=r.number,
    )


def collect(board, r, d):
    from ..transport import record_stage

    j = r.shipment
    at = d["at"]
    check_time(r, at)
    day = timezone.localdate(at)
    guard(j, day=day)
    if j.ready_on and r.purpose in ("first", "main"):
        ensure(day >= j.ready_on, "实际提货早于备货日，请核对时间。")
    if r.purpose != "first":
        ensure(not j.milestones.filter(occurred_on__gt=day).exists(), "实际提货早于已记录的节点。")
    if r.purpose == "last":
        release_for_delivery(j, at)
    if r.purpose == "first":
        ensure(j.stage in (Stage.DRAFT, Stage.BOOKED), "本票已完成取货阶段。")
    event(board, r, d, "collect", "moving", collected_at=at)
    if r.purpose in ("main", "leg"):
        if not r.leg_id or r.leg.sequence == 1:
            if not r.leg_id:
                start_haul(j, at)
            record_stage(board.req, j, Stage.DEPARTED, day, d["evidence"])
        if r.leg_id:
            route_event(board, r, "depart", d)


def receive(board, r, d):
    from ..transport import record_stage

    j = r.shipment
    total = r.received + d["pieces"]
    ensure(total <= r.basis["packages"], "本次签收超出未交接件数。")
    d["receipt"] = " ".join(d["receipt"].split()).upper()
    ensure(
        len(d["receipt"]) <= 120 and not r.history.filter(receipt=d["receipt"]).exists(),
        "请核对签收凭单，原委托不得重复入账。",
    )
    complete = total == r.basis["packages"]
    event(
        board,
        r,
        d,
        "receive",
        "done" if complete else "moving",
        received=total,
        received_at=d["at"] if complete else None,
    )
    if not complete:
        return
    if r.leg_id:
        route_event(board, r, "arrive", d)
        if j.legs.filter(sequence__gt=r.leg.sequence, void_reason="").exists():
            return
    day = timezone.localdate(d["at"])
    if r.purpose in ("leg", "main"):
        record_stage(board.req, j, Stage.ARRIVED, day, d["evidence"])
    if r.purpose == "last":
        record_stage(board.req, j, Stage.DELIVERED, day, d["evidence"])


def reopen(board, r, d):
    ensure(d["forecast"] >= d["at"], "预计交付时间应在异常处理之后。")
    event(
        board,
        r,
        d,
        "recover",
        "moving" if r.collected_at else "accepted",
        incident="",
        forecast=d["forecast"],
    )


def change(board, r, d):
    ensure(not r.collected_at, "已有提货事实，请在异常处理中核对后续交接。")
    event(board, r, d, "void", "void")


def unbooked(r):
    return (
        r.state == "accepted"
        and r.purpose == "main"
        and not r.shipment.consol_id
        and r.shipment.stage == Stage.DRAFT
    )


def next_action(r):
    if unbooked(r):
        return "book"
    return {
        "ready": "send",
        "sent": "accept",
        "hold": "recover",
        "moving": "receive",
        "accepted": "collect",
    }.get(r.state, "")

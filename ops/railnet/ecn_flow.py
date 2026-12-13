# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Keep ECN releases, partner decisions and physical evidence separate."""

from django.db.models import Q
from django.utils import timezone

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import amount_text, ensure
from ..controls.registers import independent
from ..rail import common as c
from ..rail import delivery
from ..rail.models import RailAuthority
from . import ecn
from .flow import digest
from .models import RailEcn, RailEcnMessage
from .telematics import timestamp

LINKS = "rail-ecn"
MAIL = "rail-ecn-messages"
STATES = {
    "draft": "待复核|In review",
    "active": "待交接|Open",
    "advised": "已预告或更正|Advised",
    "awaiting": "待接方答复|Awaiting reply",
    "accepted": "已确认交接|Acknowledged",
    "refused": "拒绝交接|Refused",
    "delivered": "已核交付通知|Delivery advised",
    "void": "已终止|Terminated",
    "rejected": "复核退回|Rejected internally",
}
STATUS = {k: STATES[k] for k in ("draft", "rejected")}
STATUS.update(
    ready="待交出|Ready",
    sent="已交出|Dispatched",
    applied="已核收|Verified",
    void="已撤回|Withdrawn",
)
PENDING = ("draft", "ready")
ENDED = ("void", "rejected")
NEXT = {
    "active": ("PRN", "ECN"),
    "advised": ("INFE", "ECN"),
    "awaiting": ecn.ANSWERS,
    "refused": ("INFE", "ECN"),
    "accepted": ("AOD",),
}
STAGES = dict(
    PRN="advised", INFE="advised", ECN="awaiting", ACK="accepted", NACK="refused", AOD="delivered"
)


def incoming(a):
    return (a.side == "take") == (a.state not in ("awaiting", "accepted"))


def options(a):
    return {k: ecn.TYPES[k] for k in NEXT.get(a.state, ())}


def free(a):
    return a.state in NEXT and not a.messages.filter(state__in=PENDING).exists()


def office(board, r, slug, text="", urgent=False):
    path = route(slug, r.pk)
    resolve_action(board.req, path, "rail-ecn", r.state)
    if text:
        request_action(board.req, path, "rail-ecn", r.number + " · " + text, urgent=urgent)


def watch(board, a):
    action = {
        "draft": "核实 ECN 范围及伙伴约定",
        "awaiting": "核实 ECN 伙伴答复",
        "refused": "跟进 ECN 拒绝交接",
    }.get(a.state, "")
    office(board, a, LINKS, action, a.state == "refused")


def no_transfer(a):
    if a.usage == "P":
        ensure(
            not RailAuthority.objects.filter(
                hop__loads__coverage__note=a.note,
                kind="transition",
                active=True,
                call__station=a.note.boundary,
            ).exists(),
            "已有转换凭据，不能倒填正式交接。",
        )


def valid(a):
    ensure(a.basis == ecn.scope(a), "运单、约定或授权来源已变化，请重新核实。")
    if not a.exchanged:
        no_transfer(a)


def setup(board, d, keys):
    t = {k: d.pop(k) for k in keys}
    t.update(conversion=t["conversion"].isoformat(), charged=amount_text(t["charged"]))
    a = board.add(RailEcn, "REC", author=board.req.member, terms=t, **d)
    a.basis = ecn.scope(a)
    no_transfer(a)
    ecn.schema.inspect(ecn.make(a, "PRN", dict(identifier="1", reference="CHECK"), timezone.now()))
    a.save(update_fields=["basis"])
    revise(a.note)
    watch(board, a)
    return a


def approve(board, a, d):
    independent(board, a)
    ok = d["decision"] == "accept"
    if ok:
        valid(a)
        ecn.schema.catalogue()
    revise(
        a, state="active" if ok else "rejected", reviewer=board.req.member, decision=d["evidence"]
    )
    revise(a.note)
    watch(board, a)


def terminate(board, a, d):
    ensure(free(a) and not a.exchanged, "请先核对在途消息或已确认的交接。")
    c.chronological(d["at"], a.last_at or a.note.accepted_at)
    if a.last_at:
        independent(board, a)
    revise(
        a,
        state="void",
        reason=d["evidence"],
        termination=dict(d, at=d["at"].isoformat(), actor=board.req.member.user.username),
    )
    revise(a.note)
    watch(board, a)


def last(a):
    prev = a.messages.filter(state__in=("applied", "sent")).order_by("-pk").first()
    if prev:
        ensure(
            prev.edition == a.edition
            and prev.payload == a.payload
            and digest(prev.original) == prev.checksum,
            "已核报文与版本记录不符。",
        )
    else:
        ensure(a.edition == -1 and not a.payload, "请先核实历史版本。")
    return prev


def validate(a, raw, inbound, received):
    valid(a)
    ensure(a.state in NEXT and inbound == incoming(a), "请核实交接方向和次序。")
    data = ecn.inspect(a, raw, inbound, received)
    kind = data["message"]
    ensure(kind in options(a), "本阶段不能处理此类消息。")
    prev = last(a)
    changes = data["facts"]["changes"]
    history = prev.facts["changes"] if prev else []
    changed = bool(prev and data["payload"] != a.payload)
    ensure(
        (kind == "INFE") == changed, "更正请使用 INFE 并实际更新内容，交接及答复须与上版完全相符。"
    )
    ensure(
        data["edition"] == max(0, a.edition) + int(changed) and changes[: len(history)] == history,
        "版本或历史更正记录不符。",
    )
    if changed:
        item = changes[-1]
        ensure(
            item["CarrierCode"] == ecn.pair(a, inbound)[2]
            and timestamp(item["DateTime"]) >= a.last_at,
            "请核实本次更正人和更正时间。",
        )
    answer = kind in ecn.ANSWERS
    if answer:
        ensure(
            prev and prev.message == "ECN" and prev.inbound != inbound, "找不到对应的待确认交接。"
        )
    return dict(data, reply_to_id=prev.pk if answer else None)


def stage(board, a, d, inbound, generated=False):
    ensure(free(a), "尚有消息未处理。")
    received = d.get("received") or timezone.now()
    c.chronological(received, a.last_at or a.note.accepted_at)
    if generated:
        raw = ecn.make(a, d["message"], d, received, last(a))
    else:
        raw = d["original"]
    data = validate(a, raw, inbound, received)
    conflicts = RailEcnMessage.objects.filter(
        workspace=board.ws, usage=a.usage, sender=data["sender"]
    )
    ensure(
        not conflicts.filter(
            Q(identifier=data["identifier"]) | Q(reference=data["reference"])
        ).exists(),
        "该发送系统的交换号或消息引用已登记。",
    )
    msg = board.add(
        RailEcnMessage,
        "REM",
        agreement=a,
        author=board.req.member,
        inbound=inbound,
        received=received,
        evidence=d["evidence"],
        original=raw,
        checksum=digest(raw),
        **data,
    )
    record_event(
        board.req,
        msg,
        "receive" if inbound else "prepare",
        source=a.number,
        checksum=msg.checksum,
        message=msg.message,
    )
    office(board, a, LINKS)
    office(board, msg, MAIL, "复核 ECN · " + msg.message, msg.message == "NACK")
    return MAIL, msg


def verify(msg):
    ensure(digest(msg.original) == msg.checksum, "文件摘要不符。")
    data = validate(msg.agreement, msg.original, msg.inbound, msg.received)
    ensure(all(getattr(msg, k) == v for k, v in data.items()), "请核对报文记录。")
    if msg.message == "AOD":
        r = msg.agreement.note.plan.order
        ensure(
            r.state == "done" and r.last_at <= timestamp(msg.facts["created"]),
            "请先核实该批货物的签收结果及时间。",
        )
        delivery.require_receipts([r], None)


def apply(board, msg, at):
    a = msg.agreement
    state = STAGES[msg.message]
    revise(
        a,
        state=state,
        last_at=at,
        edition=msg.edition,
        payload=msg.payload,
        exchanged=at if msg.message == "ACK" else a.exchanged,
    )
    record_event(
        board.req,
        a,
        "apply_ecn",
        packet=msg.number,
        kind=msg.message,
        edition=msg.edition,
        state=a.state,
    )
    revise(a.note)
    watch(board, a)


def review(board, msg, d):
    independent(board, msg)
    ok = d["decision"] == "accept"
    if ok:
        verify(msg)
    target = ("applied" if msg.inbound else "ready") if ok else "rejected"
    revise(msg, reviewer=board.req.member, decision=d["evidence"], state=target)
    office(board, msg, MAIL, "核对 ECN 交出凭证" if target == "ready" else "")
    if target == "applied":
        apply(board, msg, msg.received)
    else:
        revise(msg.agreement)
        if not ok:
            watch(board, msg.agreement)


def dispatch(board, msg, d):
    verify(msg)
    c.chronological(d["at"], msg.received)
    revise(
        msg,
        state="sent",
        sent=d["at"],
        dispatch=dict(d, at=d["at"].isoformat(), actor=board.req.member.user.username),
    )
    office(board, msg, MAIL)
    apply(board, msg, d["at"])


def withdraw(board, msg, d):
    revise(msg, state="void", reason=d["evidence"])
    office(board, msg, MAIL)
    revise(msg.agreement)
    watch(board, msg.agreement)


def transition(h, station, at):
    pool = RailEcn.objects.filter(
        usage="P", note__boundary=station, note__coverage__active=True, note__coverage__load__hop=h
    ).exclude(state__in=ENDED)
    for a in pool.select_related("note", "partner").distinct():
        ensure(
            a.state in ("accepted", "delivered") and a.exchanged and a.exchanged <= at,
            "请核对正式 ECN 交接确认及时间。",
        )
        valid(a)
        answer = last(a)
        if answer and answer.message == "AOD":
            answer = a.messages.filter(message="ACK", state__in=("sent", "applied")).first()
        ensure(
            answer
            and answer.message == "ACK"
            and answer.reply_to_id
            and answer.payload == answer.reply_to.payload
            and digest(answer.original) == answer.checksum
            and digest(answer.reply_to.original) == answer.reply_to.checksum,
            "请核实确认和交接原文。",
        )


def revoke(board, n, at):
    for a in n.ecn_links.exclude(state__in=ENDED):
        ensure(a.usage == "T", "须先核实正式 ECN 约定及交接。")
        c.chronological(at, a.last_at)
        for msg in a.messages.filter(state__in=PENDING):
            revise(msg, state="void", reason="原运单撤销")
            office(board, msg, MAIL)
        revise(
            a,
            state="void",
            reason="原运单撤销",
            termination=dict(actor=board.req.member.user.username, at=at.isoformat()),
        )
        office(board, a, LINKS)

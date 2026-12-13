# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Separate internal review, physical execution, transport receipts and business results."""

from hashlib import sha256

from django.utils import timezone

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import canonical_digest, ensure
from ..controls.registers import independent
from ..rail import common as c
from ..rail import operations as ops
from ..rail import timetable as t
from . import telematics as tel
from . import xsd
from .models import RailChannel, RailPacket, RailResponse

CHANNEL = "rail-channels"
PACKET = "rail-packets"
CHANNEL_STATES = {
    "draft": "待核实|Pending",
    "rejected": "退回|Rejected",
    "active": "已启用|Active",
    "retired": "已停用|Retired",
}
STATES = {
    "draft": "待核对|Pending",
    "checked": "已核对|Verified",
    "adopted": "已入实绩|Applied",
    "rejected": "审核退回|Review rejected",
    "void": "已撤回|Withdrawn",
    "ready": "可交出|Ready",
    "sent": "已交出|Dispatched",
    "failed": "对方退回|Declined",
    "accepted": "业务确认|Business accepted",
}
RESPONSES = {
    "ack": "接口已收|Interface ACK",
    "nack": "接口拒收|NACK",
    "receipt": "收件通知|Receipt notice",
    "warning": "处理警告|Warning",
    "error": "处理失败|Processing failure",
    "accept": "业务接受|Business accepted",
    "decline": "业务退回|Business declined",
}
REPLIES = (tel.ACK, tel.RECEIPT, tel.ERROR)


def signature(train):
    return canonical_digest(
        train.number,
        train.carrier_id,
        train.service,
        train.reference,
        train.gauge,
        [(x.pk, x.station_id, x.station.place, x.start, x.end) for x in t.calls(train)],
    )


def validate_channel(r):
    ensure(
        r.partner.active and r.train.state in ("open", "present", "running", "finished"),
        "请核对伙伴和班列状态。",
    )
    ensure(r.basis == signature(r.train), "班次或时刻已变化，请重新核对交换约定。")
    tel.compatible(r.local, r.remote, r.service)


def setup(board, d):
    train = d["train"]
    tel.compatible(d["local"], d["remote"], d["service"])
    profile = tel.profile(train, d)
    r = board.add(
        RailChannel,
        "RCH",
        protocol=tel.PROTOCOL,
        basis=signature(train),
        profile=profile,
        author=board.req.member,
        **d,
    )
    validate_channel(r)
    request_action(
        board.req,
        route(CHANNEL, r.pk),
        "rail-channel",
        r.number + " · 核实铁路交换授权",
        urgent=False,
    )
    return r


def approve(board, r, d):
    independent(board, r)
    ok = d["decision"] == "accept"
    if ok:
        validate_channel(r)
        xsd.schemas()
    revise(
        r, state="active" if ok else "rejected", decision=d["evidence"], reviewer=board.req.member
    )
    resolve_action(board.req, route(CHANNEL, r.pk), "rail-channel", d["evidence"])


def retire(board, r, d):
    ensure(
        not r.packets.filter(state__in=("draft", "ready", "sent")).exists(),
        "请先处理待审、待交及待核回执。",
    )
    revise(r, state="retired", reason=d["evidence"])


def live(r):
    ensure(r.state == "active", "该通道未启用。")
    validate_channel(r)


def digest(raw):
    return sha256(raw.encode("utf-8")).hexdigest()


def remind(board, r):
    path = route(PACKET, r.pk)
    resolve_action(board.req, path, "rail-packet", r.state)
    if r.state in ("draft", "ready", "sent"):
        action = {
            "draft": "独立核对铁路报文",
            "ready": "核对铁路报文交出",
            "sent": "跟进对方处理回执",
        }[r.state]
        request_action(
            board.req,
            path,
            "rail-packet",
            r.number + " · " + action,
            r.identifier,
            urgent=r.inbound,
        )


def referenced(data, inbound, received):
    remote = data["reference"]
    if not remote:
        return
    if inbound:
        ensure(remote.sent and remote.sent <= received, "原报文尚未交出或回执时间不符。")
        if data["message"] != tel.ACK:
            ensure(data["prepared"] >= remote.sent, "回复早于原报文交出。")
        ensure(remote.state == "sent", "原报文已结案。")
        if data["message"] == tel.ACK:
            ensure(not remote.ack, "已有生效的接口确认。")
    else:
        ensure(
            remote.state in ("checked", "adopted") and remote.received <= received,
            "原消息尚未核对。",
        )


def create(board, channel, d, out=False):
    live(channel)
    event = d.get("event")
    if out:
        received = timezone.now()
        raw = tel.build(channel, d.get("message", tel.RECEIPT), event, received, d.get("reference"))
    else:
        received = d["received"]
        c.chronological(received)
        raw = d["original"]
    facts = tel.inspect(channel, raw, not out, received)
    referenced(facts, not out, received)
    checksum = digest(raw)
    pool = RailPacket.objects.filter(workspace=board.ws)
    ensure(
        not pool.filter(sender=facts["sender"], identifier=facts["identifier"]).exists()
        and not pool.filter(checksum=checksum).exists(),
        "铁路报文标识或原文重复。",
    )
    if out and facts["reference"]:
        ensure(
            not channel.packets.filter(
                inbound=False, reference=facts["reference"], message=tel.RECEIPT
            )
            .exclude(state__in=("rejected", "void", "failed"))
            .exists(),
            "该消息已有收件通知。",
        )
    packet = board.add(
        RailPacket,
        "RXML",
        author=board.req.member,
        channel=channel,
        event=event,
        inbound=not out,
        original=raw,
        checksum=checksum,
        received=received,
        evidence=d["evidence"],
        **facts,
    )
    record_event(
        board.req,
        packet,
        "prepare" if out else "receive",
        identifier=packet.identifier,
        checksum=checksum,
    )
    remind(board, packet)
    return PACKET, packet


def compare(m):
    live(m.channel)
    ensure(digest(m.original) == m.checksum, "原文摘要不符。")
    data = tel.inspect(m.channel, m.original, m.inbound, m.received)
    ensure(all(getattr(m, k) == v for k, v in data.items()), "报文摘要或来源发生变化。")
    referenced(data, m.inbound, m.received)
    if m.event_id and not m.inbound:
        ensure(
            m.event.train_id == m.channel.train_id and m.event.kind in ("depart", "arrive"),
            "来源班列不符。",
        )
        rows = m.details["rows"]
        ensure(
            all(
                v["call"] == m.event.call_id and tel.timestamp(v["at"]) == m.event.at for v in rows
            ),
            "原始到发实绩已变。",
        )
        if m.message == tel.WAGONS:
            ensure([v["wagon"] for v in rows] == m.event.details["vehicles"], "实际车号不符。")


def response(board, m, decision, d, notice=None):
    ensure(not m.inbound and m.state == "sent", "该报文不在待回执状态。")
    c.chronological(d["at"], m.sent)
    if not notice:
        latest = m.decisions.order_by("-at").first()
        ensure(not latest or latest.at <= d["at"], "业务回复早于相关记录。")
    row = board.add(
        RailResponse, packet=m, actor=board.req.member, notice=notice, decision=decision, **d
    )
    attrs = {}
    if decision in ("accept", "decline", "error", "nack"):
        attrs.update(state="accepted" if decision == "accept" else "failed", result=decision)
    if decision in ("ack", "nack"):
        attrs.update(ack=decision)
    if decision == "receipt":
        ensure(
            not m.decisions.filter(decision=decision).exclude(pk=row.pk).exists(),
            "收件回执已经登记。",
        )
    revise(m, **attrs)
    record_event(
        board.req,
        row,
        "rail_result",
        m.number,
        decision=decision,
        notice=notice.number if notice else "",
    )
    if m.state != "sent":
        remind(board, m)


def apply_reply(board, m, d):
    parent = m.reference
    if m.message == tel.ACK:
        status = m.details["status"].lower()
    elif m.message == tel.ERROR:
        status = "error" if any(int(v["severity"]) == 2 for v in m.details["errors"]) else "warning"
    else:
        status = "receipt"
    response(
        board,
        parent,
        status,
        dict(at=m.received, reference=m.identifier, counterparty=m.sender, evidence=d["evidence"]),
        m,
    )
    record_event(board.req, parent, "notice", packet=m.number, result=status)


def review(board, m, d):
    independent(board, m)
    if d["decision"] == "accept":
        compare(m)
        if m.inbound and m.reference_id:
            apply_reply(board, m, d)
        state = "checked" if m.inbound else "ready"
    else:
        state = "rejected"
    revise(m, state=state, reviewer=board.req.member, decision=d["evidence"])
    remind(board, m)


def withdraw(board, m, d):
    revise(m, state="void", reason=d["evidence"])
    remind(board, m)


def dispatch(board, m, d):
    compare(m)
    c.chronological(d["at"], m.prepared)
    revise(
        m,
        by=board.req.member,
        sent=d["at"],
        proof=d["evidence"],
        dispatch=d["reference"],
        state="sent",
    )
    remind(board, m)


def settle(board, m, d):
    decision = d.pop("decision")
    ensure(not m.replies.filter(state="draft").exists(), "请先核对已登记的对方回执。")
    response(board, m, decision, d)


def conflicts(m):
    if not m.inbound or m.message != tel.ACTUAL:
        return []
    row = m.details["rows"][0]
    pool = (
        RailPacket.objects.filter(channel__train=m.channel.train, inbound=True, message=tel.ACTUAL)
        .exclude(pk=m.pk)
        .exclude(state="rejected")
        .only("number", "details", "received", "identifier", "state")
    )
    others = []
    for other in pool:
        incoming = other.details["rows"][0]
        if (
            incoming["call"] == row["call"]
            and incoming["status"] == row["status"]
            and (
                m.details["status"] != "1"
                or other.details["status"] != "1"
                or incoming["at"] != row["at"]
            )
        ):
            others.append(other)
    return others


def adopt(board, m, d):
    independent(board, m)
    compare(m)
    ensure(
        m.inbound and m.message == tel.ACTUAL and m.details["status"] == "1",
        "仅可采用未经修订的运行实绩。",
    )
    ensure(not conflicts(m), "同站实绩另有更正、撤回或时间冲突，请核实后按实际交接回执办理。")
    train = m.channel.train
    report = m.details["rows"][0]
    at = tel.timestamp(report["at"])
    kind = report["status"]
    data = dict(
        wagons=d["wagons"],
        reference=m.number,
        counterparty=m.channel.partner.name[:140],
        at=at,
        evidence=d["evidence"],
    )
    if kind in ("01", "03"):
        ensure(train.state == "running" and report["seq"] == train.current + 1, "与待到站点不符。")
        ops.arrive(board, train, data)
        action = "arrive"
    else:
        ensure(
            kind in ("02", "04") and train.state == "present" and report["seq"] == train.current,
            "与待发站点不符。",
        )
        ops.depart(board, train, data)
        action = "depart"
    event = train.events.get(call_id=report["call"], kind=action, reference=m.number)
    revise(m, event=event, state="adopted")
    record_event(board.req, train, "rail_adopt", event=event.number, packet=m.number)


def guard_change(train):
    ensure(not train.channels.filter(state="active").exists(), "请先核对在用铁路交换约定及待回执。")

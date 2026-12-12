# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Optional protocol boundary. Registering a draft never grants release."""

from hashlib import sha256

from django.utils import timezone

from ..access import Conflict, record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import canonical_digest, ensure
from ..controls.registers import independent
from ..transit import process
from ..transit.preparation import check
from . import protocol, schema
from .models import TransitMessage

CHANNEL = "ncts-channels"
PACKET = "ncts-messages"
STATES = {
    "draft": "待审|Pending",
    "checked": "可交接|Reviewed",
    "handed": "已交接|Handed off",
    "applied": "已关联事件|Applied",
    "rejected": "未采纳|Rejected",
    "returned": "外部退回|Returned",
}
DIRECT = {"accept", "authorize", "unload", "release", "discharge", "arrive", "deny", "ack"}


def enforced(r):
    return r.guarantee.program == "ncts" and r.ncts_channels.filter(state="active").exists()


def clear(r):
    if r.guarantee.program == "ncts":
        ensure(
            not TransitMessage.objects.filter(
                channel__movement=r, inbound=True, state="draft"
            ).exists(),
            "请先核对待审过境回执。",
        )


def live(c):
    ensure(
        c.state == "active" and c.movement.guarantee.program == "ncts",
        "请先核实在用的 NCTS 通信资料。",
    )
    ensure(c.movement.state not in process.FINAL, "该转关已关闭，请核对来源。")


def task(board, m):
    path = route(PACKET, m.pk)
    resolve_action(board.req, path, "ncts", STATES[m.state].split("|")[0])
    if m.state in ("draft", "checked"):
        request_action(
            board.req,
            path,
            "ncts",
            f"{m.message_type} · {m.channel.movement.number} · {STATES[m.state].split('|')[0]}",
            m.identifier,
            urgent=m.inbound,
        )


def register(board, c, d, kind=None):
    live(c)
    r = c.movement
    if kind:
        clear(r)
        raw, at = protocol.build(c, kind, d)
        received = timezone.now()
    else:
        raw, at, received = d["original"], d["effective"], d["received"]
        ensure(at <= received <= timezone.now(), "请核实实际事件、接收时间和当前时间的次序。")
    facts = protocol.assess(c, raw, at, not kind)
    digest = sha256(raw.encode()).hexdigest()
    pool = TransitMessage.objects.filter(workspace=board.ws)
    ensure(
        not pool.filter(sender=facts["sender"], identifier=facts["identifier"]).exists()
        and not pool.filter(checksum=digest).exists(),
        "请勿重复登记消息。",
    )
    if kind:
        ensure(
            not c.packets.filter(
                inbound=False, message_type=kind, state__in=["draft", "checked", "handed"]
            ).exists(),
            "该业务已有同用途的有效报文。",
        )
    m = board.add(
        TransitMessage,
        "NCT",
        channel=c,
        inbound=not bool(kind),
        original=raw,
        author=board.req.member,
        checksum=digest,
        spec=schema.VERSION,
        received=received,
        effective=at,
        evidence=d["evidence"],
        movement_version=r.version,
        **facts,
    )
    task(board, m)
    return PACKET, m


def recheck(m):
    c = m.channel
    r = c.movement
    live(c)
    if not m.inbound:
        clear(r)
        if m.movement_version != r.version:
            raise Conflict("转关业务已变化，请重新制备报文。")
        check(r)
    ensure(
        m.spec == schema.VERSION and sha256(m.original.encode()).hexdigest() == m.checksum,
        "原文或规范版本有变化。",
    )
    facts = protocol.assess(c, m.original, m.effective, m.inbound)
    ensure(
        canonical_digest(facts) == canonical_digest({k: getattr(m, k) for k in facts}),
        "报文依据已有变化。",
    )
    return facts["details"]


def apply_event(board, m, why):
    r = m.channel.movement
    info = m.details
    k = info["action"]
    if k in ("hold", "incident") and r.state in ("permission", "released", "discharged"):
        # A later adverse notice invalidates an earlier destination decision.
        r.state = "tallied"
        r.released_at = None
        r.discharged_at = None
    if k == "unload" and (
        arrival := m.channel.packets.filter(message_type=protocol.ARRIVAL, state="handed").first()
    ):
        ensure(arrival.handed <= m.effective, "卸货许可早于实际交付抵达通知。")
    if k == "release":
        tally = r.events.filter(kind="tally").last()
        ensure(
            tally
            and (
                tally.detail["discrepancy"]
                or m.channel.packets.filter(
                    message_type=protocol.UNLOADING, state="handed", handed__lte=m.effective
                ).exists()
            ),
            "请先核实对应卸货申报的实际交接。",
        )
    action = dict(
        at=max(m.effective, r.last_at) if r.last_at and k in ("hold", "incident") else m.effective,
        identifier="NCTS-" + m.number,
        reference=info["mrn"] or info["lrn"] or info["correlation"],
        kind=k,
        evidence=why,
        office=info["office"],
    )
    process.event(board, r, action, wire=True)
    event = r.events.get(identifier=action["identifier"])
    record_event(
        board.req,
        r,
        "ncts_" + k,
        message=m.number,
        identifier=m.identifier,
        event=event.pk,
        version=r.version,
    )
    if m.message_type == "CC057C" and info["correlation"]:
        previous = m.channel.packets.filter(
            inbound=False, state="handed", identifier=info["correlation"]
        ).first()
        if previous:
            if previous.message_type == protocol.ARRIVAL and r.state == "arrived":
                revise(r, state="moving", arrived_at=None)
            revise(previous, state="returned")
            record_event(board.req, previous, "returned", notice=m.number)
    return event


def review(board, m, d):
    independent(board, m)
    accepted = d["decision"] == "accept"
    event = None
    if accepted:
        recheck(m)
        if m.inbound:
            event = apply_event(board, m, d["evidence"])
        status = "applied" if m.inbound else "checked"
    else:
        status = "rejected"
    revise(m, state=status, reviewer=board.req.member, decision=d["evidence"], event=event)
    task(board, m)


def handoff(board, m, d):
    recheck(m)
    ensure(
        max(m.received, m.effective) <= d["handed"] <= timezone.now(),
        "请核对实际报送时刻，不能早于制单或业务事件。",
    )
    event = None
    if m.message_type == protocol.ARRIVAL:
        event = apply_event(board, m, d["evidence"])
    else:
        event = m.channel.movement.events.get(kind="tally")
    revise(
        m,
        state="handed",
        handed=d["handed"],
        external=d["external"],
        proof=d["evidence"],
        clerk=board.req.member,
        event=event,
    )
    task(board, m)

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A physical arrival is distinct from customs and carrier approval to move on."""

from collections import defaultdict

from ..access import LEADS, record_event, require, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..models import Role
from . import common as c
from . import timetable as t
from .models import RailAuthority, RailCoverage

AUTHORITY = {
    "exit": "出境手续|Outbound formalities",
    "entry": "入境手续|Inbound formalities",
    "carrier": "承运方交接|Carrier interchange",
    "reload": "换装许可|Transfer clearance",
    "transition": "共同运单规则转换|Common note transition",
    "reissue": "重办承运交接|Reconsignment",
}
BORDER = {"exit", "entry"}
OFFICERS = (*LEADS, Role.CUSTOMS)
HANDOFF = ("carrier", "reload", "transition", "reissue")
EFFECT = {"confirmed": "已核实|Confirmed", "exempt": "凭据确认不适用|Confirmed not applicable"}


def at_station(train):
    return train.state == "present"


def active(train):
    return train.hops.exclude(state__in=("void", "held")).select_related(
        "plan__order__shipment",
        "plan__order__leg",
        "train__carrier",
        "first__station",
        "last__station",
    )


def at(train):
    return active(train).filter(first__seq__lte=train.current, last__seq__gte=train.current)


def previous(h):
    return (
        h.plan.hops.select_related("train", "last__station").get(seq=h.seq - 1)
        if h.seq > 1
        else None
    )


def needed(h, stops, seq):
    if not h.first.seq <= seq <= h.last.seq:
        return set()
    required = set()
    stop = stops[seq - 1]
    country = stop.station.place[:2]
    if h.first.seq < seq and stops[seq - 2].station.place[:2] != country:
        required.add("entry")
    if h.last.seq > seq and stops[seq].station.place[:2] != country:
        required.add("exit")
    if h.first.seq == seq and h.seq > 1 and not h.departed_at:
        prev = previous(h)
        if prev.train.carrier_id != h.train.carrier_id:
            required.add("carrier")
        if h.loads.filter(transfer="reload").exists():
            required.add("reload")
    if h.last.seq > seq:
        coverage = RailCoverage.objects.filter(load__hop=h, active=True)
        if coverage.filter(note__boundary=stop.station).exists():
            required.add("transition")
        if (
            seq == h.first.seq
            and not h.departed_at
            and coverage.filter(note__first=h.seq, note__predecessor__isnull=False).exists()
        ):
            required.add("reissue")
    return required


def pending(train):
    if not at_station(train):
        return []
    stops = t.calls(train)
    existing = defaultdict(set)
    for hop, kind in (
        stops[train.current - 1].authorities.filter(active=True).values_list("hop_id", "kind")
    ):
        existing[hop].add(kind)
    return [
        (h, k)
        for h in at(train).exclude(state="done")
        for k in sorted(needed(h, stops, train.current) - existing[h.pk])
    ]


def remind(board, train):
    work = route(c.TRAINS, train.pk)
    if pending(train):
        request_action(board.req, work, "rail-clear", train.service + " · 待核实跨境或承运交接")
    else:
        resolve_action(board.req, work, "rail-clear", "当前交接已核对")


def check(h, stops, seq, at, phase):
    required = needed(h, stops, seq)
    if phase == "load":
        required.discard("exit")
    if phase == "unload":
        required.intersection_update({"entry"})
    current = set(
        h.authorities.filter(active=True, call=stops[seq - 1], at__lte=at).values_list(
            "kind", flat=True
        )
    )
    missing = required - current
    ensure(
        not missing,
        h.plan.order.number
        + " · 请先核实 "
        + "、".join(AUTHORITY[k].split("|")[0] for k in sorted(missing)),
    )


def approve(board, train, d):
    stops = t.calls(train)
    hop = d["hop"]
    kind = d["kind"]
    ensure(hop.train_id == train.pk and hop.state not in ("done", "void", "held"), "承运段不可用。")
    ensure(kind in needed(hop, stops, train.current), "此处无需该项手续。")
    if kind in BORDER:
        require(board.req, OFFICERS)
    else:
        require(board.req, c.OFFICE)
        ensure(d["effect"] == "confirmed", "交接需要实际核准。")
    order = hop.plan.order
    c.chronological(d["at"], order.confirmed_at)
    if kind == "transition":
        from ..railnet import ecn_flow

        ecn_flow.transition(hop, stops[train.current - 1].station, d["at"])
    if kind in HANDOFF:
        ensure(hop.state in ("planned", "moving"), "请核对交接顺序。")
        if kind in ("transition", "reissue"):
            ensure(
                hop.loads.filter(
                    coverage__active=True,
                    coverage__note__state="accepted",
                    coverage__note__accepted_at__lte=d["at"],
                ).count()
                == hop.loads.count(),
                "运单尚未签认。",
            )
        prior = previous(hop) if hop.first.seq == train.current and not hop.departed_at else None
        if prior:
            ensure(prior.unloaded_at and prior.unloaded_at <= d["at"], "上段尚未完成交接。")
    item = board.add(RailAuthority, call=stops[train.current - 1], actor=board.req.member, **d)
    record_event(
        board.req,
        item,
        "authority",
        order.number,
        kind=kind,
        point=d["point"],
        reference=d["reference"],
        effect=d["effect"],
    )
    revise(order)
    remind(board, train)


def withdraw(board, train, d):
    item = d["authority"]
    ensure(
        item.call.seq == train.current and item.hop.train_id == train.pk and item.active,
        "请确认当前车站仍在使用此凭证。",
    )
    if item.kind == "entry":
        ensure(item.hop.state in ("moving", "arrived"), "请核实货物交接。")
    elif item.kind != "exit":
        ensure(item.hop.state in ("planned", "moving"), "车站已使用交接凭据。")
    c.chronological(d["at"], item.at)
    revise(
        item,
        active=False,
        withdrawal=dict(
            at=d["at"].isoformat(), actor=board.req.member.user.username, reason=d["evidence"]
        ),
    )
    record_event(board.req, item, "withdraw", item.reference, reason=d["evidence"])
    revise(item.hop.plan.order)
    remind(board, train)

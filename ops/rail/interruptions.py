# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Keep detached freight in custody even when its original train has left."""

from collections import defaultdict
from datetime import timedelta

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..controls.registers import independent
from . import clearance as gate
from . import common as c
from . import operations as ops
from . import timetable as t
from .models import RailIncidentHop, RailIssue, RailLoad, RailNotice, RailSetAside

SLUG = "rail-issues"
STATES = {"open": "跟进中|Open", "cleared": "已恢复|Resumed", "rerouted": "已改配|Reassigned"}
KINDS = {
    "delay": "晚点通报|Delay",
    "hold": "整列滞留|Service held",
    "split": "在途分离|Separated en route",
    "miss": "未能接车|Missed connection",
}
ISOLATE = ("split", "miss")
HELD = ("isolated", "missed")


def deadline(hop):
    later = hop.plan.hops.filter(seq=hop.seq + 1).select_related("train", "first__station").first()
    if later:
        return later.first.end - timedelta(minutes=later.first.station.transfer), later.train.number
    return hop.plan.order.deadline, ""


def estimate(issue, until):
    call = issue.call
    delta = max(timedelta(), until - call.end)
    affected = []
    for item in issue.affected_hops.select_related(
        "hop__plan__order", "last__station", "first"
    ).order_by("pk"):
        h = item.hop
        target, onward = deadline(h)
        projected = item.last.start + delta
        affected.append(
            dict(
                id=h.plan.order_id,
                order=h.plan.order.number,
                next=onward,
                projected=projected.isoformat(),
                target=target.isoformat(),
                buffer=int((target - projected).total_seconds() // 60),
            )
        )
    return dict(
        expected=until.isoformat(), minutes=int(delta.total_seconds() // 60), bookings=affected
    )


def selection(train, stop, kind, rows, at):
    ensure(
        train.state == "present" and train.current < train.calls.count(),
        "请在有后续区间的在站班列办理。",
    )
    chosen = c.picked(rows, "slot")
    ensure(chosen, "请选择待处理车皮。")
    split = kind == "split"
    for slot in chosen:
        ensure(slot.train_id == train.pk and t.on(slot, train.current), "请核对本站待发车皮。")
        if split:
            ensure(
                slot.state == "coupled"
                and slot.first.seq < stop.seq
                and slot.wagon.station_id == stop.station_id,
                "仅可分离已抵站的过路车皮。",
            )
        else:
            ensure(
                slot.state == "planned" and slot.first_id == stop.pk,
                "仅可登记本站未编入的计划车辆。",
            )
    ids = [x.pk for x in chosen]
    loads = RailLoad.objects.filter(slot_id__in=ids).exclude(state__in=("void", "unloaded"))
    ensure(
        not loads.exclude(state="moving" if split else "planned").exists(),
        "选中车辆还有其他本站或后站作业，请先核实。",
    )
    items = list(gate.active(train).filter(pk__in=loads.values("hop_id")).order_by("pk"))
    for h in items:
        ensure(
            (h.state == "moving" and h.first.seq < stop.seq < h.last.seq)
            if split
            else (h.state == "planned" and h.first_id == stop.pk),
            "尚有本次无法改配的承运段。",
        )
        ensure(
            not h.loads.exclude(slot_id__in=ids).exclude(state="void").exists(),
            h.plan.order.number + " · 请将同一段的所有货批一同选择。",
        )
        if split:
            gate.check(h, t.calls(train), stop.seq, at, "unload")
        ensure(
            not h.authorities.filter(call=stop, active=True).exclude(kind="entry").exists(),
            "请先核实并撤回本站未用的出站或交接手续。",
        )
    return chosen, items


def isolate(board, issue, chosen, items, receipt):
    split = issue.kind == "split"
    stop = issue.call
    history = defaultdict(dict)
    for h in items:
        for x in ops.lots(h):
            if split:
                for seq in range(h.first.seq, stop.seq):
                    old = history[x.slot_id].get(str(seq), 0)
                    history[x.slot_id][str(seq)] = old + x.lot.gross
            revise(x, state="held")
        revise(h, state="held")
        revise(h.plan.order)
        record_event(
            board.req, h.plan.order, issue.kind, issue=issue.number, train=issue.train.number
        )
    for slot in chosen:
        board.add(
            RailSetAside,
            issue=issue,
            slot=slot,
            last=slot.last,
            weights={k: str(v) for k, v in history[slot.pk].items()},
        )
        if split:
            ops.handling(board, slot, receipt, "isolate")
            revise(slot, state="isolated", last=stop, reason=issue.number)
        else:
            revise(slot, state="missed", reason=issue.number)
        record_event(board.req, slot, issue.kind, slot.wagon.serial, issue=issue.number)
    t.held_task(board, issue.train)
    gate.remind(board, issue.train)


def report(board, train, d):
    kind = d["kind"]
    rows = d.pop("slots")
    stop = t.calls(train)[train.current - 1]
    c.chronological(d["at"], train.last_at)
    ensure(d["expected"] >= d["at"], "预计恢复早于通报。")
    if kind in ISOLATE:
        chosen, items = selection(train, stop, kind, rows, d["at"])
    else:
        ensure(not rows, "整列通报无需指定车辆。")
        chosen = []
        items = list(
            gate.active(train).exclude(state__in=("done", "held")).filter(last__seq__gte=stop.seq)
        )
    issue = board.add(
        RailIssue, "RI", train=train, call=stop, author=board.req.member, state="open", **d
    )
    event = ops.trace(
        board,
        train,
        stop,
        kind,
        d,
        state=train.state,
        issue=issue.number,
        vehicles=[s.wagon.serial for s in chosen],
    )
    for h in items:
        board.add(
            RailIncidentHop,
            issue=issue,
            hop=h,
            first=h.first,
            last=h.last,
            allocations=[
                dict(id=x.pk, lot=x.lot.mark, wagon=x.slot.wagon.serial, slot=x.slot_id)
                for x in ops.lots(h)
            ],
        )
    if kind in ISOLATE:
        isolate(board, issue, chosen, items, event)
    revise(issue, analysis=estimate(issue, issue.expected))
    record_event(
        board.req, issue, "report", train=train.number, kind=kind, reference=issue.reference
    )
    request_action(
        board.req,
        route(SLUG, issue.pk),
        "rail-recovery",
        train.service + " · 核实铁路" + KINDS[kind].split("|")[0],
        shipment=items[0].plan.order.shipment if len(items) == 1 else None,
    )
    return SLUG, issue


def last_time(issue):
    last = issue.updates.order_by("-pk").first()
    return last.at if last else issue.at


def update(board, issue, d):
    c.chronological(d["at"], last_time(issue))
    ensure(d["expected"] >= d["at"], "预计恢复应不早于通知。")
    analysis = estimate(issue, d["expected"])
    notice = board.add(RailNotice, issue=issue, actor=board.req.member, analysis=analysis, **d)
    revise(issue, expected=d["expected"])
    record_event(board.req, notice, "delay", issue=issue.number, reference=notice.reference)


def finish(board, issue, d, alternative=None, **details):
    independent(board, issue)
    c.chronological(d["at"], last_time(issue))
    if not alternative:
        ensure(issue.kind not in ISOLATE, "车辆分离后须落实改配。")
        train = issue.train
        if issue.kind == "hold":
            stop = t.calls(train)[train.current - 1]
            ops.trace(board, train, stop, "clear", d, state=train.state, issue=issue.number)
        else:
            revise(train)
    revise(
        issue,
        state="rerouted" if alternative else "cleared",
        alternative=alternative,
        reviewer=board.req.member,
        decision=d["evidence"],
        resolved_at=d["at"],
        resolution=dict(reference=d["reference"], counterparty=d["counterparty"], **details),
    )
    resolve_action(board.req, route(SLUG, issue.pk), "rail-recovery", d["evidence"])


def return_origin(board, train, d):
    ensure(
        train.current == 1 and not train.calls.filter(outbound__isnull=False).exists(),
        "已有发出实绩。",
    )
    ensure(not train.incidents.filter(state="open").exists(), "请先解决在办异常。")
    ensure(
        not train.calls.filter(authorities__active=True).exists(), "请先撤回尚未使用的本站手续。"
    )
    ensure(
        not train.hops.filter(state__in=("moving", "held", "arrived", "done")).exists(),
        "仍有在途或待改配的货载。",
    )
    ensure(not train.reliefs.exists(), "改配后的接续车次须保持独立交接记录。")
    attached = list(t.bookings(train.slots.filter(state="coupled")))
    loaded = list(gate.active(train).filter(state="loaded"))
    ensure(
        len(attached) == d["wagons"] and len(loaded) == d["orders"],
        "请按实际退编车辆和卸回委托数核对。",
    )
    stop = t.calls(train)[0]
    event = ops.trace(
        board,
        train,
        stop,
        "reverse",
        d,
        state="open",
        vehicles=[x.wagon.serial for x in attached],
        orders=[h.plan.order.number for h in loaded],
    )
    for h in loaded:
        for x in ops.lots(h):
            revise(x, state="planned")
        revise(h, state="planned", loaded_at=None)
        revise(h.plan.order)
        record_event(board.req, h.plan.order, "return_to_origin", event=event.number)
    for x in attached:
        ops.handling(board, x, event, "reverse")
        revise(x, state="planned")
    revise(train, current=0)
    gate.remind(board, train)

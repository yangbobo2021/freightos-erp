# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Amend only the unfinished portion of the same rotation."""

from dataclasses import dataclass
from datetime import UTC, timedelta
from math import ceil

from django.db.models import Q

from ..access import record_event, revise
from ..boards.base import note, option, route, suggestions, table
from ..boards.duties import request_action, resolve_action
from ..boards.freight import canonical_digest, ensure
from ..controls.registers import independent
from . import common as c
from . import fleet, quays, rotations, solver
from .models import RiverAllocation, RiverCall, RiverChange, RiverNotice

BOARD = "river-changes"


@dataclass(frozen=True)
class Shift:
    call: RiverCall
    visit: solver.Visit

    def values(self, new):
        original = self.call
        m = self.visit if new else original
        return dict(
            seq=original.seq,
            terminal=original.terminal.code,
            visit=original.visit,
            window=m.window.pk,
            berth=m.window.berth,
            start=m.start.isoformat(),
            end=m.end.isoformat(),
            idle=m.idle,
        )

    def changed(self):
        return self.values(True) != self.values(False)


def pending(r):
    return r.changes.filter(state="draft").exists()


def open_run(r):
    ensure(not pending(r), "请先核实待审的驳运改泊。")


def timing(r, d):
    calls = list(rotations.current(r))
    remaining = [x for x in calls if x.state != "departed"]
    ensure(remaining and r.state in ("booked", "moving"), "该航次不可调整。")
    x = remaining[0]
    prior = calls[x.seq - 2] if x.seq > 1 else None
    last = r.movements.order_by("-at").first()
    latest_response = r.logs.filter(revision=r.revision, kind="accept").order_by("-at").first()
    c.actual(d["notified"], last.at if last else latest_response.at)
    first = d["earliest"].astimezone(UTC)
    ensure(
        d["notified"] <= first <= d["latest"] and first >= x.start,
        "新时刻早于当前预约、通知或晚于时限。",
    )
    keep = []
    ensure(
        not r.changes.filter(state="active", accepted__gt=d["notified"]).exists(),
        "通知早于先前的改泊回执。",
    )
    if x.arrived:
        ensure(first > x.end and first <= x.window.end, "已靠泊只能在原泊位开放时段内延长。")
        quays.available(x.window)
        ensure(
            not x.window.calls.filter(
                Q(held=True) | Q(state="departed"), start__lt=first, end__gt=x.end
            )
            .exclude(pk=x.pk)
            .exists(),
            "延长后与另一挂靠冲突。",
        )
        keep = [Shift(x, solver.Visit(0, x.window, x.start, first, x.window.end, x.sail, x.idle))]
        remaining = remaining[1:]
        if remaining:
            first += timedelta(minutes=remaining[0].sail)
    elif prior:
        first = max(first, prior.departed + timedelta(minutes=x.sail))
    return remaining, keep, first, prior


def plans(r):
    return (
        RiverAllocation.objects.filter(hops__run=r, hops__loads__active=True, state="active")
        .select_related("order")
        .distinct()
        .order_by("id")
    )


def impact(r, changes, allocations):
    by_call = {x.call.pk: x.visit for x in changes}
    issues = []
    for p in allocations:
        order = p.order
        rescue = getattr(p, "rescue", None)
        ready, deadline = (
            (max(rescue.ready, rescue.booked), rescue.deadline)
            if rescue
            else (max(order.ready, order.confirmed), order.deadline)
        )
        hops = list(
            p.hops.filter(loads__active=True)
            .distinct()
            .select_related("first__terminal", "last")
            .order_by("seq")
        )
        prior = None
        for h in hops:
            start = by_call.get(h.first_id, h.first).start
            end = by_call.get(h.last_id, h.last).end + timedelta(minutes=h.delay)
            if prior is None:
                if start < ready:
                    issues.append((order.number, "ready"))
            elif prior + timedelta(minutes=h.first.terminal.transfer) > start:
                issues.append((order.number, "transfer"))
            prior = end
        if prior and prior > deadline:
            issues.append((order.number, "due"))
    updates = (
        RiverNotice.objects.filter(call_id__in=by_call, load__active=True)
        .exclude(state__in=("used", "void"))
        .select_related("load__lot__order")
        .order_by("pk")
    )
    for n in updates:
        v = by_call[n.call_id]
        if (
            n.state in ("sent", "recall")
            or n.state == "accepted"
            and (n.valid_to <= v.start or n.valid_from >= v.end)
        ):
            issues.append((n.load.lot.order.number, "notice"))
    return sorted({tuple(x) for x in issues})


RISKS = {
    "ready": "早于就绪|Before readiness",
    "transfer": "转驳可能误接|Connection risk",
    "due": "可能超期|Deadline risk",
    "notice": "需复核提送预报|Check terminal response",
}


def calculate(board, r, d):
    remaining, keep, first, prior = timing(r, d)
    if remaining:
        if d["latest"] <= first:
            return [], False
        stops = [
            dict(terminal=x.terminal, sail=x.sail if i else 0, moves=x.moves, loose=x.loose)
            for i, x in enumerate(remaining)
        ]
        args = dict(
            formation=r.formation,
            earliest=first,
            latest=d["latest"],
            policy=d["policy"],
            buffer=r.plan["buffer"],
            stops=stops,
            paths=[],
            exclude=r.pk,
        )
        found, truncated, _, _ = solver.candidates(board, args)
    else:
        found, truncated = [("", ())], False
    results = []
    live = list(plans(r))
    for _, path in found:
        steps = list(keep)
        for x, v in zip(remaining, path, strict=True):
            if steps:
                prev = steps[-1].visit.end
            elif prior:
                prev = prior.departed
            else:
                prev = None
            idle = ceil((v.start - prev).total_seconds() / 60) - x.sail if prev else 0
            steps.append(
                Shift(x, solver.Visit(v.step, v.window, v.start, v.end, v.limit, x.sail, idle))
            )
        start = r.start if prior or keep else steps[0].visit.start
        end = steps[-1].visit.end
        if solver.rotations(board.ws, r.formation, start, end, r.pk).exists():
            continue
        if not any(x.changed() for x in steps):
            continue
        fleet.usable_set(
            r.formation,
            c.local(steps[0].call.terminal, steps[0].visit.start).date(),
            c.local(steps[-1].call.terminal, end).date(),
        )
        risks = impact(r, steps, live)
        key = canonical_digest(
            r.pk,
            r.revision,
            d["earliest"].astimezone(UTC),
            d["latest"].astimezone(UTC),
            d["policy"],
            d["notified"].astimezone(UTC),
            [[s.values(False), s.values(True), s.visit.window.version] for s in steps],
            risks,
            [(p.pk, p.version) for p in live],
        )
        results.append((key, steps, risks))
    return results, truncated


def submit(board, r, d):
    open_run(r)
    found, _ = calculate(board, r, d)
    selected = next((item for item in found if item[0] == d["snapshot"]), None)
    ensure(selected, "时窗或受影响业务已变，请重新测算。")
    _, rows, risks = selected
    change = board.add(
        RiverChange,
        "IWC",
        run=r,
        author=board.req.member,
        before=[x.values(False) for x in rows],
        after=[x.values(True) for x in rows],
        risks=risks,
        **d,
    )
    request_action(
        board.req, route(BOARD, change.pk), "river-shift", r.voyage + " · 核实码头改泊与衔接"
    )
    return BOARD, change


def preview(board, r, d):
    from ..boards.base import label

    open_run(r)
    found, truncated = calculate(board, r, d)
    options = []
    for key, rows, risks in found:
        text = f"{r.voyage} · {c.here(rows[-1].call.terminal, rows[-1].visit.end)}"
        options.append(
            option(
                [text, text],
                [
                    f"重排 {len(rows)} 站 · {len(risks)} 项风险",
                    f"{len(rows)} calls · {len(risks)} risks",
                ],
                dict(snapshot=key, **d),
                [
                    table(
                        "后续作业|Remaining calls",
                        [
                            "站序|Call",
                            "码头|Terminal",
                            "原开始|Previous",
                            "泊位|Berth",
                            "新开始|New start",
                            "新结束|New end",
                        ],
                        [
                            [
                                s.call.seq,
                                c.terminal(s.call.terminal),
                                c.here(s.call.terminal, s.call.start),
                                s.visit.window.berth,
                                c.here(s.call.terminal, s.visit.start),
                                c.here(s.call.terminal, s.visit.end),
                            ]
                            for s in rows
                        ],
                    ),
                    table(
                        "需关注|Affected orders",
                        ["委托|Order", "风险|Risk"],
                        [[ref, label(RISKS[risk])] for ref, risk in risks],
                    ),
                ],
            )
        )
    notes = []
    if truncated:
        notes.append(note("搜索达到上限。|Search truncated.", "warning"))
    if not options:
        notes.append(
            note(
                "没有不同且可用的时段，请检查后续活动和可用泊位。|No viable change. Check later assignments and window availability.",
                "warning",
            )
        )
    return suggestions(
        "propose_shift",
        options,
        "只重排未完成的站次，原预约保留至核准。|Only unfinished calls change. Prior slots remain until approval.",
        notes,
    )


def refresh(board, r, issues):
    for plan in plans(r):
        hops = list(
            plan.hops.filter(loads__active=True)
            .distinct()
            .select_related("first", "last")
            .order_by("seq")
        )
        last = hops[-1]
        revise(
            plan,
            start=hops[0].first.start,
            end=last.last.end,
            expected=last.last.end + timedelta(minutes=last.delay),
        )
        o = plan.order
        revise(o)
        risks = any(number == o.number for number, _ in issues)
        if risks:
            request_action(
                board.req,
                route(c.ORDERS, o.pk),
                "river-risk",
                o.number + " · 改泊后请核实转船、交期和预报",
                shipment=o.shipment,
            )
        else:
            resolve_action(board.req, route(c.ORDERS, o.pk), "river-risk", "衔接时间已核对")


def review(board, item, d):
    independent(board, item)
    r = item.run
    approved = d["decision"] == "accept"
    if approved:
        ensure(d["at"], "请填写改泊回执时间。")
        c.actual(d["at"], item.notified)
        rows, _ = calculate(
            board,
            r,
            dict(
                earliest=item.earliest,
                latest=item.latest,
                policy=item.policy,
                notified=item.notified,
            ),
        )
        current = next((seq for key, seq, _ in rows if key == item.snapshot), None)
        ensure(current, "原提议已不可用，请退回后重排。")
        refs = {x["seq"]: x for x in d["confirmations"]}
        ensure(
            len(refs) == len(d["confirmations"])
            and set(refs) == {s.call.seq for s in current if s.changed()},
            "请逐项提供已变更挂靠回执。",
        )
        for step in current:
            if not step.changed():
                continue
            x, v = step.call, step.visit
            ensure(refs[x.seq]["visit"] == x.visit and d["at"] < v.end, "访问号或回执时间不符。")
            revise(x, window=v.window, start=v.start, end=v.end, idle=v.idle)
        calls = list(rotations.current(r))
        revise(r, start=calls[0].start, end=calls[-1].end, latest=item.latest)
        refresh(board, r, item.risks)
        quays.update(board, r)
    else:
        ensure(not d["confirmations"] and not d.get("at"), "退回时请清空受理信息。")
        revise(r)
    revise(
        item,
        state="active" if approved else "rejected",
        reviewer=board.req.member,
        decision=d["evidence"],
        accepted=d.get("at"),
        confirmations=d["confirmations"],
    )
    resolve_action(board.req, route(BOARD, item.pk), "river-shift", d["evidence"])
    record_event(board.req, r, "shift_review", change=item.number, decision=d["decision"])

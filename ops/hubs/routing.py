# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Bounded timetable search with lane-specific delay quantiles, rechecked on commit."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from math import ceil

from django.utils import timezone

from ..access import Conflict, record_event, revise
from ..boards.base import group, label, note, option, stamp, suggestions, table
from ..boards.duties import resolve_action
from ..boards.freight import digest, ensure
from ..freight import verify_legs
from ..models import Leg, Stage
from ..movement import Mode
from .common import (
    TRANSPORT,
    available,
    committed,
    current,
    fits,
    path,
    ready_at,
    required,
    residual,
    touch,
)
from .models import HubPlan, Passage, ServiceRun

LIMIT = 3000
EXAMINE = 30000


def fingerprint(job, runs, history, plan):
    return digest(
        job.pk,
        job.version,
        plan.version if plan else 0,
        [
            (s.pk, s.version, s.start.version, s.end.version, history.get(key(s), (0, 0)))
            for s in runs
        ],
    )


def key(run):
    return run.start_id, run.end_id, run.mode, run.carrier


def delays(ws, as_of):
    # No data that arrived after the planning instant. Route, mode, supplier and time all matter.
    history = defaultdict(list)
    for s in ServiceRun.objects.filter(
        workspace=ws, state="done", received_at__lte=min(timezone.now(), as_of)
    ).order_by("-received_at", "-id")[:5000]:
        samples = history[key(s)]
        if len(samples) < 32:
            samples.append(max(0, ceil((s.received_at - s.arrive).total_seconds() / 60)))
    return {k: (sorted(v)[ceil(len(v) * 0.75) - 1], len(v)) for k, v in history.items()}


def mode_ok(job, types):
    return len(types) >= 2 if job.mode == Mode.MULTIMODAL else job.mode in types


@dataclass
class Start:
    finished: list
    old: list
    masks: set
    station: object
    seen: set
    ready: object
    categories: set


def prep(job, data, plan):
    from ..operator_hooks import uncommitted

    uncommitted(job)
    start = data["ready"]
    deadline = data["deadline"]
    ensure(not deadline or deadline > start, "交付时限须晚于可发运时间。")
    ensure(job.weight and job.volume and job.packages, "请先补齐单票实装件数、毛重和体积。")
    ensure(not job.ready_on or timezone.localdate(start) >= job.ready_on, "不能早于单票备货日。")
    rows = []
    if plan:
        ensure(plan.state in ("transit", "reserved", "missed"), "当前计划不能改配。")
        rows = current(plan)
        ensure(
            rows and all(p.state in ("reserved", "done") for p in rows),
            "正在运输或复核差异，请先完成本段交接。",
        )
    else:
        from ..carriage.guards import operator

        operator(job, "main")
        ensure(
            job.stage in (Stage.DRAFT, Stage.BOOKED)
            and not job.legs.filter(void_reason="").exists(),
            "请在草稿或已订舱单票安排分段之前制定枢纽计划。",
        )
    fixed = [p for p in rows if p.state == "done"]
    last = fixed[-1] if fixed else None
    if last:
        ensure(
            start >= max(ready_at(last), last.run.arrive), "可发运时间须覆盖末次交接和换装缓冲。"
        )
    return Start(
        fixed,
        rows[len(fixed) :],
        {p.run.mode for p in fixed},
        last.run.end if last else None,
        {p.run.start_id for p in fixed},
        start,
        required(job),
    )


def next_time(run, history, policy):
    delay = history.get(key(run), (0, 0))[0] if policy == "reliable" else 0
    return run.arrive + timedelta(minutes=delay)


def propose(board, data, plan=None):
    job = plan.shipment if plan else data["shipment"]
    start = prep(job, data, plan)
    history = delays(board.ws, start.ready)
    policy = data["policy"]
    cutoff = min(
        data["deadline"] or start.ready + timedelta(days=180), start.ready + timedelta(days=180)
    )
    runs = list(
        ServiceRun.objects.select_related("start__agent", "end__agent")
        .filter(workspace=board.ws, state="open", depart__gte=start.ready, arrive__lte=cutoff)
        .order_by("depart", "id")[: LIMIT + 1]
    )
    restricted = len(runs) > LIMIT
    used = committed([s.pk for s in runs[:LIMIT]], plan)
    network = defaultdict(list)
    key0 = start.station.pk if start.station else -1
    missed = 0
    for s in runs[:LIMIT]:
        if not available(s, start.categories) or not fits(job, s, used):
            missed += 1
            continue
        network[s.start_id].append(s)
        if not start.station and s.start.place == job.origin:
            network[-1].append(s)
    candidates = []
    count = 0
    todo = [(key0, start.ready, [], start.seen, start.masks)]
    while todo and count < EXAMINE:
        station, earliest, route, seen, types = todo.pop()
        for s in network[station]:
            count += 1
            if count > EXAMINE:
                break
            if s.depart < earliest or s.end_id in seen:
                continue
            eta = next_time(s, history, policy)
            if eta > cutoff:
                continue
            moves = route + [s]
            modes = types | {s.mode}
            if s.end.place == job.destination:
                if mode_ok(job, modes):
                    candidates.append((eta, moves))
            elif len(moves) < 8 and s.end_id in network:
                todo.append(
                    (
                        s.end_id,
                        eta + timedelta(minutes=s.end.transfer),
                        moves,
                        seen | {s.start_id},
                        modes,
                    )
                )

    def rank(pair):
        eta, moves = pair
        return (
            (len(moves), eta) if policy == "few" else (eta, len(moves)),
            tuple(s.pk for s in moves),
        )

    choices = []
    for eta, moves in sorted(candidates, key=rank)[:5]:
        values = {
            "ready": start.ready,
            "deadline": data["deadline"],
            "policy": policy,
            "route": [{"run": s.pk} for s in moves],
            "snapshot": fingerprint(job, moves, history, plan),
        }
        if not plan:
            values["shipment"] = job.pk
        names = " → ".join([moves[0].start.code, *[s.end.code for s in moves]])
        rows = []
        for s in moves:
            delay, n = history.get(key(s), (0, 0))
            rows.append(
                [
                    s.service,
                    label(TRANSPORT[s.mode]),
                    stamp(s.depart),
                    stamp(s.arrive),
                    f"{n} / +{delay}",
                    s.end.transfer,
                    " / ".join(str(v) for v in residual(s, used)),
                ]
            )
        choices.append(
            option(
                names,
                [f"{len(moves)} 段 · {job.goods}", f"{len(moves)} legs · {job.goods}"],
                values,
                [
                    group(
                        "到站测算|Timing",
                        [
                            ("预计到站|Arrival", stamp(eta)),
                            ("最晚到站|Due", stamp(data["deadline"])),
                        ],
                    ),
                    table(
                        "接驳余量|Available space",
                        [
                            "班次|Service",
                            "运输|Mode",
                            "启运|Departure",
                            "计划到达|Scheduled",
                            "历史样本 / P75 分钟|Samples / P75 minutes",
                            "换装分钟|Transfer min",
                            "可用件 / kg / m³|Free pcs / kg / m³",
                        ],
                        rows,
                    ),
                ],
            )
        )
    notes = [
        note(
            "延误取同站点、方式、承运人的实际到站记录，最多 32 班。无历史时采用班表。|Delay uses up to 32 past services with the same terminals, mode and carrier. The timetable is used with no history."
        )
    ]
    if restricted or count >= EXAMINE:
        notes.append(
            note(
                "达到搜索上限，请缩短交付窗口或手动选班。|Search truncated. Narrow the window or select manually.",
                "warning",
            )
        )
    if not choices:
        notes.append(
            note(
                "没有符合条件的线路，请核对始末站、时效、运力和专项服务。|No path found. Check stations, dates, capacity and special handling.",
                "warning",
            )
        )
    return suggestions(
        "change" if plan else "new",
        choices,
        [
            f"搜索 180 天内、最多 8 段的接驳。排除 {missed} 个受限班次。",
            f"Up to eight legs within 180 days. {missed} services excluded.",
        ],
        notes,
    )


def withdraw(board, passages, why):
    for p in passages:
        ensure(p.state == "reserved", "不能撤销已交接的运力。")
        revise(p, state="void", reason=why)
        revise(p.leg, void_reason=why)
        revise(p.run)
        record_event(board.req, p.run, "release", p.plan.number, reason=why)


def reserve(board, d, plan=None):
    job = plan.shipment if plan else d["shipment"]
    start = prep(job, d, plan)
    runs = [x["run"] for x in d["route"]]
    ensure(len(start.finished) + len(runs) <= 100, "总段数超出范围。")
    ensure(len({s.pk for s in runs}) == len(runs), "不能重复选择班次。")
    history = delays(board.ws, start.ready)
    if d["snapshot"] and d["snapshot"] != fingerprint(job, runs, history, plan):
        raise Conflict("线路、预测或货量已更新，请重新选线。")
    used = committed([s.pk for s in runs], plan)
    earliest = start.ready
    station = start.station
    seen = start.seen
    for s in runs:
        ensure(available(s, start.categories), "站点代理、专项服务或班次不适用。")
        ensure(fits(job, s, used), "班次余量不足。")
        ensure(
            station == s.start if station else s.start.place == job.origin, "请从当前站点连续配载。"
        )
        ensure(s.end_id not in seen, "线路不应重复经过同一站点。")
        ensure(s.depart >= earliest, "班次无法满足货期、到站预测或换装时间。")
        eta = next_time(s, history, d["policy"])
        earliest = eta + timedelta(minutes=s.end.transfer)
        seen.add(s.start_id)
        station = s.end
    ensure(runs[-1].end.place == job.destination, "末站与单票不符。")
    ensure(mode_ok(job, start.masks | {s.mode for s in runs}), "运输方式与单票不匹配。")
    ensure(not d["deadline"] or eta <= d["deadline"], "预计到站超过交期。")
    attrs = {k: d[k] for k in ("ready", "deadline", "policy", "evidence")}
    if plan:
        withdraw(board, start.old, d["evidence"])
        revise(plan, state="transit" if start.finished else "reserved", **attrs)
        resolve_action(board.req, path(plan), "missed", d["evidence"])
    else:
        plan = board.add(HubPlan, "HP", shipment=job, **attrs)
    for n, s in enumerate(runs, len(start.finished) + 1):
        leg = board.add(
            Leg,
            shipment=job,
            sequence=n,
            mode=s.mode,
            carrier=s.carrier,
            service=s.service,
            reference=plan.number,
            origin=s.start.place,
            destination=s.end.place,
            depart_at=s.depart,
            arrive_at=s.arrive,
        )
        delay, sample = history.get(key(s), (0, 0))
        board.add(
            Passage,
            plan=plan,
            run=s,
            leg=leg,
            sample=sample,
            forecast=delay,
            evidence=d["evidence"],
        )
        s.refresh_from_db()
        revise(s)
        record_event(board.req, s, "allocate", plan.number, job=job.pk, sequence=n)
    verify_legs(job)
    touch(board.req, job, "hub_route", plan=plan.number, runs=[s.number for s in runs])
    return plan

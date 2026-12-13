# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Candidate paths, observed delay and binding capacity reservations."""

from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from datetime import timedelta
from math import ceil

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import record_event, revise
from ..boards.base import note, option, suggestions, table
from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, ensure
from . import capacity, fleet, notices, orders, rotations
from . import common as c
from .models import RiverAllocation, RiverCall, RiverHop, RiverLoad, RiverVoyage

POLICIES = {
    "few": "少转驳|Fewest transfers",
    "fast": "最早完成|Earliest finish",
    "reliable": "历史迟延缓冲|Historical delay buffer",
}
REASONS = {
    "handling": "装卸余量不足|Insufficient handling capacity",
    "contract": "区间合同余量不足|Contract capacity exhausted",
    "vessel": "逐船能力或货类不符|Vessel capacity or scope",
    "held": "航次或窗口暂停|Unavailable rotation",
    "transfer": "转驳条件或时间不符|Transfer conditions",
    "late": "超出时限或历史缓冲不足|Deadline or delay buffer",
    "limited": "达到搜索上限|Search truncated",
}
MAX_RUNS = 96
MAX_STEPS = 6000
MAX_PATHS = 400


@dataclass(frozen=True)
class Edge:
    run: RiverVoyage
    first: RiverCall
    last: RiverCall
    layout: capacity.Layout
    samples: int
    delay: int

    @property
    def expected(self):
        return self.last.end + timedelta(minutes=self.delay)


def delays(r, cutoff):
    history = (
        RiverCall.objects.filter(
            workspace=r.workspace,
            run__formation__operator_id=r.operator_id,
            state="departed",
            departed__lte=min(cutoff, timezone.now()),
        )
        .order_by("-departed", "-pk")
        .values_list("terminal_id", "end", "departed")
    )
    by_site = defaultdict(list)
    for site, end, actual in history[:3000]:
        if len(by_site[site]) < 30:
            by_site[site].append(max(0, ceil((actual - end).total_seconds() / 60)))
    return {
        k: (len(v), sorted(v)[ceil(0.8 * len(v)) - 1] if len(v) >= 5 else 0)
        for k, v in by_site.items()
    }


def terminals(r, x, kinds):
    t = x.terminal
    return orders.service(r) in t.services and all(cat in t.categories for cat in kinds)


def context(r, d):
    return dict(
        policy=d["policy"],
        via=d["via"].pk if d["via"] else None,
        run=d["run"].pk if d["run"] else None,
    )


def score(seq, policy):
    end = seq[-1].last.end
    if policy == "few":
        return len(seq), end
    if policy == "fast":
        return end, len(seq)
    return seq[-1].expected, len(seq), end


def find(r, d, rescue=None):
    lots = orders.validate(r)
    ensure(len(lots) <= 1000, "请将超过千批的业务拆分委托。")
    kinds = orders.categories(r)
    counts = Counter()
    threshold = max(r.ready, r.confirmed)
    start_id, deadline, transfers = r.origin_id, r.deadline, r.transfers
    if rescue:
        start_id, deadline, transfers = rescue.terminal_id, rescue.deadline, rescue.transfers
        threshold = max(threshold, rescue.ready, rescue.released)
    pool = (
        RiverVoyage.objects.filter(
            workspace=r.workspace,
            state="booked",
            formation__operator=r.operator,
            end__gt=threshold,
            start__lt=deadline,
        )
        .select_related("formation__operator")
        .order_by("start", "pk")
    )
    if rescue:
        pool = pool.exclude(pk=rescue.hop.run_id)
    if d["run"] and transfers == 0:
        pool = pool.filter(pk=d["run"].pk)
    runs = list(pool[: MAX_RUNS + 1])
    if len(runs) > MAX_RUNS:
        counts["limited"] += 1
    runs = runs[:MAX_RUNS]
    ledger = {}
    start_at = defaultdict(list)
    used = capacity.occupation(runs)
    for run in runs:
        try:
            calls = rotations.ready(run)
        except ValidationError:
            counts["held"] += 1
            continue
        ledger[run.pk] = capacity.Ledger(run, calls, fleet.members(run.formation), used[run.pk])
        for x in calls[:-1]:
            if x.start >= threshold and terminals(r, x, kinds):
                start_at[x.terminal_id].append((run, x))
    learn = delays(r, threshold)
    queue = deque([(start_id, threshold, ())])
    paths = []
    memo = {}
    checks = 0
    while queue and checks < MAX_STEPS and len(paths) < MAX_PATHS:
        place, ready, path = queue.popleft()
        for run, first in start_at[place]:
            if not path and d["run"] and run != d["run"]:
                continue
            if path and (run.pk in {edge.run.pk for edge in path} or first.start < ready):
                counts["transfer"] += 1
                continue
            if first.start < ready:
                continue
            for last in ledger[run.pk].calls[first.seq :]:
                checks += 1
                if checks > MAX_STEPS:
                    break
                direct = last.terminal_id == r.destination_id
                if not terminals(r, last, kinds):
                    continue
                if direct and d["via"] and all(x.last.terminal_id != d["via"].pk for x in path):
                    continue
                if not direct and (
                    len(path) >= transfers
                    or "transfer" not in last.terminal.services
                    or last.terminal_id in {start_id, *[x.last.terminal_id for x in path]}
                ):
                    counts["transfer"] += 1
                    continue
                n, delay = learn.get(last.terminal_id, (0, 0))
                if d["policy"] != "reliable":
                    delay = 0
                if last.end + timedelta(minutes=delay) > deadline:
                    counts["late"] += 1
                    continue
                pair = (first.pk, last.pk)
                if pair not in memo:
                    memo[pair] = capacity.assign(
                        ledger[run.pk], first, last, lots, orders.service(r)
                    )
                layout, why = memo[pair]
                if not layout:
                    counts[why] += 1
                    continue
                edge = Edge(run, first, last, layout, n, delay)
                route = (*path, edge)
                if direct:
                    paths.append(route)
                    if len(paths) >= MAX_PATHS:
                        break
                else:
                    queue.append(
                        (
                            last.terminal_id,
                            edge.expected + timedelta(minutes=last.terminal.transfer),
                            route,
                        )
                    )
            if checks >= MAX_STEPS or len(paths) >= MAX_PATHS:
                break
    if queue or checks >= MAX_STEPS or len(paths) >= MAX_PATHS:
        counts["limited"] += 1
    facts = canonical_digest(
        context(r, d),
        [rescue.pk, rescue.version] if rescue else [],
        r.pk,
        r.version,
        r.booking,
        [(x.pk, x.version, x.gross, x.teu, x.seal, x.categories) for x in lots],
    )
    choices = []
    for seq in sorted(paths, key=lambda p: score(p, d["policy"]))[:5]:
        fingerprint = canonical_digest(facts, [(x.layout.key, x.samples, x.delay) for x in seq])
        choices.append((fingerprint, seq))
    return choices, counts


def preview(board, r, d, rescue=None):
    choices, counts = find(r, d, rescue)
    origin, deadline = (rescue.terminal, rescue.deadline) if rescue else (r.origin, r.deadline)
    options = []
    for key, seq in choices:
        title = " → ".join([origin.code, *[x.last.terminal.code for x in seq]])
        margin = int((deadline - seq[-1].expected).total_seconds() // 60)
        rows = []
        for i, x in enumerate(seq, 1):
            rows.append(
                [
                    i,
                    c.voyage(x.run),
                    c.here(x.first.terminal, x.first.start),
                    c.here(x.last.terminal, x.last.end),
                    x.samples,
                    x.delay,
                    " / ".join(num(v) for v in x.layout.spare),
                ]
            )
        options.append(
            option(
                [title, title],
                [
                    f"{len(seq)} 程 · 交付余量 {margin} 分钟",
                    f"{len(seq)} legs · {margin} min to deadline",
                ],
                dict(snapshot=key, **context(r, d)),
                [
                    table(
                        "衔接与余量|Connections",
                        [
                            "程|Leg",
                            "航次|Voyage",
                            "当地装货|Load local",
                            "当地卸毕|Finish local",
                            "样本|Samples",
                            "缓冲 min|Buffer min",
                            "余 kg / m³ / TEU / 插座|Free kg / m³ / TEU / plugs",
                        ],
                        rows,
                    ),
                    table(
                        "建议配载|Suggested loading",
                        ["程|Leg", "货批|Lot", "船号|Vessel", "重量 kg|Gross kg", "箱号|Container"],
                        [
                            [i, lot.mark, c.craft(v), num(lot.gross), lot.code]
                            for i, x in enumerate(seq, 1)
                            for lot, v in x.layout.placement[:100]
                        ],
                    ),
                ],
                tag=POLICIES[d["policy"]] if not options else "备选|Alternative",
            )
        )
    notes = [
        note(
            "历史缓冲按同承运人同卸点最近至多 30 次离泊迟延的第 80 百分位计。少于 5 次或选择其他目标时采用班表。每程展示前 100 个货批。|Historical buffer uses P80 departure delay from up to 30 prior calls at this terminal by this operator. Below five or for other policies the schedule applies. First 100 lots per leg shown."
        )
    ]
    for k, n in counts.most_common():
        zh, en = REASONS[k].split("|")
        notes.append(note([f"{zh} · {n}", f"{en} · {n}"], "warning" if k == "limited" else "info"))
    if not options:
        notes.append(
            note(
                "暂无匹配，请核对已受理航次、承运人、时限和转驳条件。|Check confirmed voyages, carrier, time and interchange constraints.",
                "warning",
            )
        )
    return suggestions(
        "resume" if rescue else "assign",
        options,
        "逐批核验每艘船与船组的全程余量，按预约核算码头吞吐。|Checked each lot against vessel and convoy space on every section and against terminal turnover.",
        notes,
    )


def reserve(board, r, d, rescue=None):
    paths, _ = find(r, d, rescue)
    seq = next((seq for key, seq in paths if key == d["snapshot"]), None)
    ensure(seq, "配载依据已变化，请重新测算。")
    plan = board.add(
        RiverAllocation,
        "IWP",
        order=r,
        actor=board.req.member,
        policy=d["policy"],
        fingerprint=d["snapshot"],
        evidence=d["evidence"],
        start=seq[0].first.start,
        end=seq[-1].last.end,
        expected=seq[-1].expected,
    )
    for i, x in enumerate(seq, 1):
        hop = board.add(
            RiverHop,
            plan=plan,
            seq=i,
            run=x.run,
            first=x.first,
            last=x.last,
            delay=x.delay,
            samples=x.samples,
        )
        RiverLoad.objects.bulk_create(
            [
                RiverLoad(workspace=board.ws, hop=hop, lot=lot, vessel=v)
                for lot, v in x.layout.placement
            ]
        )
        notices.build(hop)
        revise(x.run)
        record_event(board.req, x.run, "barge_allocated", plan=plan.number, order=r.number)
    revise(r, state="moving" if rescue and rescue.terminal_id != r.origin_id else "planned")
    return plan


def clear(board, r, d):
    plan = r.plans.get(state="active")
    ensure(
        not r.recoveries.filter(state="draft").exists() and not hasattr(plan, "rescue"),
        "请在甩载与接续中核实改配。",
    )
    loads = RiverLoad.objects.filter(hop__plan=plan, active=True)
    ensure(not loads.exclude(state="reserved").exists(), "请先处理实绩交接。")
    ensure(not r.shipment_id or r.shipment.stage != "departed", "全程已启运，请按异常处理。")
    from ..boards.base import route
    from ..boards.duties import resolve_action

    resolve_action(board.req, route(c.ORDERS, r.pk), "river-risk", "配载已撤回")
    notices.release(board, loads)
    loads.update(active=False, state="removed")
    for hop in plan.hops.select_related("run"):
        revise(hop.run)
        record_event(board.req, hop.run, "barge_release", plan=plan.number, order=r.number)
    revise(plan, state="void", reason=d["evidence"])
    revise(r, state="confirmed")


def check_allocated(r):
    plan = r.plans.filter(state="active").first()
    ensure(plan and not r.recoveries.filter(state="draft").exists(), "请核对在用配载。")
    for hop in plan.hops.select_related("run__formation"):
        ensure(
            hop.run.state in ("booked", "moving") and hop.first.state in ("accepted", "arrived"),
            "计划航次已变更。",
        )
        if hop.run.state == "booked":
            rotations.ready(hop.run)
        else:
            calls = rotations.current(hop.run).filter(seq__gte=hop.first.seq, seq__lte=hop.last.seq)
            from . import quays

            for x in calls:
                quays.available(x.window)
            fleet.usable_set(
                hop.run.formation,
                c.local(hop.first.terminal, hop.first.start).date(),
                c.local(hop.last.terminal, hop.last.end).date(),
            )
        ensure(
            hop.loads.filter(active=True, state__in=("reserved", "loaded")).count()
            == orders.current(r).count(),
            "存在缺失配载或未处理实绩。",
        )

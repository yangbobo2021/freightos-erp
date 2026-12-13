# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exact integer matching across wagon requirements and segment limits."""

from collections import defaultdict
from decimal import Decimal

from ..access import record_event
from ..boards.base import label, option, suggestions, table
from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, ensure
from ..planning import milli, optimize, seal, unseal
from . import common as c
from . import equipment as a
from . import timetable as t
from .models import RailWagon, TrainWagon

PURPOSE = "rail-marshalling"


def template(train, stops, v):
    first, last = v["first"], v["last"]
    ensure(1 <= first < last <= len(stops), "请检查编入、摘下站序。")
    return TrainWagon(
        workspace=train.workspace,
        train=train,
        first=stops[first - 1],
        last=stops[last - 1],
        position=v["position"],
        reserve=Decimal(str(v["reserve"])),
    )


def requirements(train, stops, requests):
    series = []
    ensure(sum(v["quantity"] for v in requests) <= 200, "每批最多推荐 200 节。")
    for v in requests:
        ensure(v["category"] in train.categories, "班列不接受该货类。")
        pattern = a.layouts([v])[0] if v["pattern"] else []
        for i in range(v["quantity"]):
            x = template(train, stops, dict(v, position=v["position"] + i))
            ensure(x.position <= 9999, "编组序位超限。")
            x.criteria = dict(
                category=v["category"],
                kind=v["kind"],
                volume=str(v["volume"]),
                pattern=pattern,
                shared=v["shared"],
            )
            series.append(x)
    return series


def suitable(x, w):
    v = x.criteria
    return (
        w.payload >= x.reserve
        and w.kind == v["kind"]
        and v["category"] in w.categories
        and Decimal(v["volume"]) <= w.volume
        and (not v["pattern"] or v["pattern"] in w.patterns)
        and (not v["shared"] or w.shared)
    )


def fingerprint(x, work):
    return canonical_digest(
        x.wagon_id,
        x.wagon.version,
        x.wagon.owner.version,
        [[w.pk, w.version, w.first.version, w.last.version] for w in work],
    )


def snapshot(x, work):
    return dict(
        wagon=x.wagon_id,
        version=fingerprint(x, work),
        first=x.first.seq,
        last=x.last.seq,
        position=x.position,
        reserve=str(x.reserve),
        criteria=x.criteria,
    )


def choices(train, stops, existing, series):
    available = RailWagon.objects.filter(
        workspace=train.workspace,
        gauge=train.gauge,
        kind__in={x.criteria["kind"] for x in series},
        owner__active=True,
        state="active",
        held=False,
    ).exclude(pk__in=[x.wagon_id for x in existing])
    fleet = list(available.select_related("owner", "station").order_by("identity", "pk")[:5001])
    ensure(len(fleet) <= 5000, "符合车种的车皮超过 5000 节，请指定其他车种或手工排车。")
    others = t.other_work([w.pk for w in fleet], train)
    eligible = []
    arcs = 0
    cache = {}
    for i, x in enumerate(series):
        key = canonical_digest(x.first_id, x.last_id, x.criteria, x.reserve)
        if key not in cache:
            lo, hi = t.period(x)
            cache[key] = [
                w
                for w in fleet
                if w.start <= lo
                and hi <= min(w.end, w.inspection)
                and suitable(x, w)
                and t.connected(w, [*others[w.pk], x])
            ]
        candidates = cache[key]
        ensure(
            candidates, f"车序 {x.position} · 无可接续的合格车皮，请核对站点、授权期、货类与需求。"
        )
        eligible.append(candidates)
        arcs += len(candidates)
        ensure(arcs <= 45000, "备选组合过多，请分批推荐。")
    return eligible, others


def solve(stops, base, series, eligible, goal):
    from ortools.sat.python import cp_model

    model = cp_model.CpModel()
    per_wagon = defaultdict(list)
    rows = []
    costs = []
    for x, options in zip(series, eligible, strict=True):
        row = []
        for w in options:
            use = model.new_bool_var("")
            per_wagon[w.pk].append(use)
            row.append((use, w))
            cost = {"fit": w.payload - x.reserve, "light": w.tare, "compact": w.length}[goal]
            costs.append(milli(cost) * use)
        model.add_exactly_one(use for use, w in row)
        rows.append(row)
    for uses in per_wagon.values():
        model.add_at_most_one(uses)
    segments = set()
    for call in stops[:-1]:
        remaining = base[call.seq]
        touching = tuple(i for i, x in enumerate(series) if t.on(x, call.seq))
        if not touching:
            continue
        numbers = [series[i].position for i in touching]
        ensure(
            len(set(numbers)) == len(numbers) and not remaining["used"].intersection(numbers),
            f"{call.station.code} · 排车序位重复。",
        )
        ensure(len(numbers) <= remaining["positions"], f"{call.station.code} · 未剩足够车数。")
        limits = milli(remaining["gross"]), milli(remaining["length"])
        if (touching, limits) in segments:
            continue
        segments.add((touching, limits))
        model.add(
            sum(milli(w.tare + series[i].reserve) * u for i in touching for u, w in rows[i])
            <= limits[0]
        )
        model.add(sum(milli(w.length) * u for i in touching for u, w in rows[i]) <= limits[1])
    model.minimize(sum(costs))
    solver, status = optimize(model)
    ensure(status != "timeout", "本次未能在时限内判定，请缩小批次。")
    ensure(solver, "各行单独有车，但无法同时满足车皮唯一性、长度及总重。")
    for x, row in zip(series, rows, strict=True):
        x.wagon = next(w for u, w in row if solver.boolean_value(u))
    return status


def plan(board, train, d):
    stops = t.calls(train)
    t.path_ready(train, stops)
    existing = t.lineup(train)
    series = requirements(train, stops, d["requests"])
    eligible, others = choices(train, stops, existing, series)
    base = t.sectors(stops, existing, validate=True)
    status = solve(stops, base, series, eligible, d["goal"])
    after = t.sectors(stops, existing + series, validate=True)
    token = seal(
        board,
        train,
        PURPOSE,
        dict(method=d["goal"], rows=[snapshot(x, others[x.wagon_id]) for x in series]),
    )
    selected = table(
        "调车建议|Proposed assignments",
        [
            "车序|Position",
            "车号|Vehicle",
            "车种|Type",
            "编入|From",
            "摘下|To",
            "最低载重 kg|Reserve kg",
            "空重 kg|Tare kg",
            "额定 kg|Payload kg",
            "长度 m|Length m",
            "合格备选|Candidates",
        ],
        [
            [
                x.position,
                c.wagon(x.wagon),
                label(c.KINDS[x.wagon.kind]),
                c.station(x.first.station),
                c.station(x.last.station),
                num(x.reserve),
                num(x.wagon.tare),
                num(x.wagon.payload),
                num(x.wagon.length),
                len(options),
            ]
            for x, options in zip(series, eligible, strict=True)
        ],
    )
    impact = table(
        "排车后余量|Remaining capacity",
        ["出站|From", "车数|Wagons", "总重 kg|Gross kg", "长度 m|Length m"],
        [
            [
                c.station(s.station),
                after[s.seq]["positions"],
                num(after[s.seq]["gross"]),
                num(after[s.seq]["length"]),
            ]
            for s in stops[:-1]
        ],
    )
    explain = {
        "fit": "最小化合计闲置载重|Minimise unused payload",
        "compact": "最小化合计车长|Minimise total length",
        "light": "最小化合计空重|Minimise tare",
    }[d["goal"]]
    return suggestions(
        "accept",
        [
            option(
                t.METHODS[d["goal"]],
                explain,
                dict(snapshot=token),
                [selected, impact],
                tag="本次候选内最优|Optimal within candidates"
                if status == "optimal"
                else "可行 · 未证最优|Feasible · not proven optimal",
            )
        ],
        "已核对现车位置、前后班次和核准限额。最低载重将从各段总重扣除。|Location, connections and limits checked. Requested payload counts towards gross weight.",
    )


def assign(board, train, d, automatic=False):
    stops = t.calls(train)
    t.path_ready(train, stops)
    if automatic:
        proposal = unseal(board, train, PURPOSE, d["snapshot"])
        method, rows = proposal["method"], proposal["rows"]
        fleet = (
            RailWagon.objects.filter(workspace=train.workspace)
            .select_related("owner")
            .in_bulk([v["wagon"] for v in rows])
        )
    else:
        method, rows = "manual", d["rows"]
        fleet = {v["wagon"].pk: v["wagon"] for v in rows}
    existing = t.lineup(train)
    ensure(
        len(fleet) == len(rows) and not set(fleet).intersection(x.wagon_id for x in existing),
        "车皮缺失或重复编入。",
    )
    others = t.other_work(fleet.keys(), train)
    additions = []
    for v in rows:
        x = template(train, stops, v)
        x.wagon = fleet[v["wagon"]] if automatic else v["wagon"]
        if automatic:
            x.criteria = v["criteria"]
            ensure(
                fingerprint(x, others[x.wagon_id]) == v["version"] and suitable(x, x.wagon),
                "排程依据或车皮状态已变，请重新计算。",
            )
        t.vehicle(train, x, others[x.wagon_id])
        x.actor = board.req.member
        x.method = method
        x.evidence = d["evidence"]
        additions.append(x)
    t.sectors(stops, existing + additions, validate=True)
    TrainWagon.objects.bulk_create(additions)
    for x in additions:
        record_event(
            board.req,
            x,
            "allocate",
            x.wagon.serial,
            train=train.number,
            method=method,
            first=x.first.seq,
            last=x.last.seq,
            position=x.position,
            reserve=str(x.reserve),
            criteria=x.criteria,
        )

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Decision service for through rail. Planning runs read-only, application revalidates."""

from collections import Counter
from time import monotonic

from ..access import record_event, revise
from ..boards.base import label, note, option, suggestions, table
from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, ensure
from ..planning import seal, unseal
from . import common as c
from . import orders as o
from . import packing as p
from . import paths as path
from .models import RailHop, RailLoad, RailPlan

PURPOSE = "rail-load"
TRANSFERS = {"start": "上车|Pickup", "reload": "换装|Reload", "stay": "原车接续|Through wagon"}
REASONS = {
    "infeasible": "合装、连续用车或区段限额冲突|Sharing, continuity or capacity conflict",
    "slot": "没有满足要求的车皮|No suitable wagon",
    "large": "匹配组合超过计算上限|Packing limit reached",
    "timeout": "在时限内未判定|Unresolved before time limit",
    "block": "整列已被占用|Exclusive service",
    "held": "停用或权属失效的车皮|Wagon unavailable",
}


def policy(d):
    ordered = [s.pk for s in c.picked(d["trains"], "train")]
    return dict(policy=d["policy"], slack=d["slack"], trains=ordered)


def inputs(r):
    ensure(r.state == "confirmed" and r.confirmed_at, "请先登记正式受理。")
    cargo = o.validate_booking(r)
    lots = list(o.lots(r).select_related("order__shipment"))
    ensure(len(lots) <= 500, "请按 500 批以内的承运委托办理配载。")
    return lots, canonical_digest(cargo, r.revision, r.operator.version, r.booking)


def itinerary(r, holds, summary, analysis):
    rows = []
    for room, figures, data in zip(holds, summary, analysis["history"], strict=True):
        leg = room.ride
        rows.append(
            [
                c.train(leg.train),
                leg.train.carrier.name,
                c.station(leg.first.station),
                c.here(leg.first.station, leg.first.end),
                c.station(leg.last.station),
                c.here(leg.last.station, leg.last.start),
                num(leg.km),
                figures["minimum"],
                data["n"],
                data["p80"] if data["p80"] is not None else label("样本不足|Limited data"),
                data["buffer"],
                data["margin"] if data["margin"] is not None else "—",
            ]
        )
    return table(
        "衔接与余量|Connections and capacity",
        [
            "班列|Train",
            "承运方|Carrier",
            "发站|From",
            "发车 · 当地|Departure · local",
            "到站|To",
            "到达 · 当地|Arrival · local",
            "里程 km|Distance km",
            "最少余重 kg|Min margin kg",
            "样本|Samples",
            "晚点 P80 分|Delay P80 min",
            "计划余量 分|Buffer min",
            "扣除晚点 分|Net min",
        ],
        rows,
    )


def selection(holds, summary, lots):
    keys = {x.pk: x for x in lots}
    return table(
        "逐段配载|Load plan",
        [
            "班列|Train",
            "批次|Lot",
            "车序|Pos",
            "车号|Wagon",
            "衔接|Connection",
            "件数|Packages",
            "含箱 kg|Gross kg",
        ],
        [
            [
                c.train(room.ride.train),
                keys[v["lot"]].mark,
                room.options[v["slot"]].slot.position,
                c.wagon(room.options[v["slot"]].slot.wagon),
                label(TRANSFERS[v["transfer"]]),
                keys[v["lot"]].packages,
                num(keys[v["lot"]].gross),
            ]
            for room, part in zip(holds, summary, strict=True)
            for v in part["assignments"]
        ],
    )


def present(board, r, params, holds, lots, solution, data, signature, status):
    summary, identity = p.check(r, lots, holds, solution)
    changed = sum(v["transfer"] == "reload" for s in summary for v in s["assignments"])
    route = [room.ride.key for room in holds]
    token = seal(
        board,
        r,
        PURPOSE,
        dict(
            source=signature,
            path=route,
            solution=solution,
            options=params,
            identity=identity,
            metrics=data,
            status=status,
        ),
    )
    arrival = c.here(r.destination, holds[-1].ride.last.start)
    n = len(route)
    risk = data["shortfall"]
    unseen = data["unknown"]
    description = (
        f"{changed} 次换装 · 晚点余量缺口 {risk} 分 · {unseen} 段样本不足|"
        f"{changed} reloads · {risk} min estimated shortfall · {unseen} sectors with limited data"
    )
    return option(
        f"{arrival} 到达 · {n} 趟班列|Arrive {arrival} · {n} services",
        description,
        dict(snapshot=token),
        [itinerary(r, holds, summary, data), selection(holds, summary, lots)],
        tag="该路径内最少换装|Fewest reloads on this path"
        if status == "optimal"
        else "可行配载|Feasible packing",
    )


def recommend(board, r, d):
    params = policy(d)
    lots, signature = inputs(r)
    services = list(path.trains(r, params["trains"]))
    routes, truncated = path.enumerate_paths(r, services, params)
    if not routes:
        if truncated:
            return suggestions(
                "",
                [],
                "搜索已达上限，请指定班列缩小范围。|Search limit reached. Choose specific services.",
            )
        return suggestions(
            "",
            [],
            "没有符合当前线路、办理范围、承运回复和时间要求的班列组合。|No service meets route, time, booking and station constraints.",
        )
    history = path.history(r, routes)
    ranked = sorted(
        ((path.score(r, a, history, params["policy"]), a) for a in routes), key=lambda v: v[0][0]
    )
    fixtures = p.fixtures({leg.train.pk for a in routes for leg in a})
    started = monotonic()
    proposals = []
    rejected = Counter()
    count = 0
    for (_, data), route in ranked:
        left = 4.5 - (monotonic() - started)
        if left < 0.15 or count >= 30 or len(proposals) >= 4:
            truncated = True
            break
        count += 1
        try:
            holds = [p.hold(r, lots[0], ride, fixtures) for ride in route]
            solution, status = p.solve(r, lots, holds, min(1.4, left))
            proposals.append(
                present(board, r, params, holds, lots, solution, data, signature, status)
            )
        except p.NoSpace as why:
            rejected[str(why)] += 1
    notes = []
    if truncated:
        notes.append(
            note(
                "展示部分候选，未穷尽全部班列和配载。|Partial search. Other services or allocations may be available.",
                "warn",
            )
        )
    for why, n in rejected.items():
        text = REASONS[why].split("|")
        notes.append(note(f"{n} 条 · {text[0]}|{n} routes · {text[1]}", "warn"))
    description = (
        f"比较 {count} 条路径。最近一年同承运方、车次、轨距和到站至少 5 次实到后才估算晚点。|"
        f"Checked {count} paths. Delay needs five actuals for this carrier, service, gauge and station in the prior year."
    )
    return suggestions("allocate", proposals, description, notes)


def approve(board, r, d):
    original = unseal(board, r, PURPOSE, d["snapshot"])
    lots, signature = inputs(r)
    ensure(signature == original["source"], "委托依据已变。")
    params = original["options"]
    route = path.rebuild(r, original["path"], params["slack"])
    fixtures = p.fixtures([x.train.pk for x in route])
    try:
        holds = [p.hold(r, lots[0], ride, fixtures) for ride in route]
    except p.NoSpace:
        ensure(False, "该班列已不可配载。")
    summary, identity = p.check(r, lots, holds, original["solution"])
    ensure(identity == original["identity"], "车皮、运力或班列已变，请重新计算。")
    updated = path.score(r, route, path.history(r, [route]), params["policy"])[1]
    ensure(updated == original["metrics"], "历史样本已变，请重新比较。")
    plan = board.add(
        RailPlan,
        "RP",
        order=r,
        actor=board.req.member,
        policy=params["policy"],
        analysis=original,
        evidence=d["evidence"],
    )
    for i, (ride, assignments) in enumerate(zip(route, summary, strict=True), 1):
        hop = board.add(
            RailHop, plan=plan, seq=i, train=ride.train, first=ride.first, last=ride.last
        )
        RailLoad.objects.bulk_create(
            [
                RailLoad(
                    workspace=board.ws,
                    hop=hop,
                    lot_id=v["lot"],
                    slot_id=v["slot"],
                    transfer=v["transfer"],
                )
                for v in assignments["assignments"]
            ]
        )
        revise(ride.train)
        record_event(board.req, ride.train, "load_plan", order=r.number, plan=plan.number)
    revise(r, state="planned")
    record_event(
        board.req, plan, "planned", order=r.number, policy=plan.policy, evidence=plan.evidence
    )
    return plan


def rollback(board, r, d):
    plan = r.plans.get(state="active")
    ensure(
        not plan.notes.exclude(state__in=("void", "rejected")).exists(), "请先按原单解除运单覆盖。"
    )
    ensure(not plan.hops.exclude(state="planned").exists(), "请先核对正在执行的配载。")
    for hop in plan.hops.select_related("train"):
        ensure(
            hop.train.state == "open" and not hop.loads.exclude(state="planned").exists(),
            "班列已经开始执行。",
        )
        for load in hop.loads.all():
            revise(load, state="void")
        revise(hop, state="void")
        revise(hop.train)
        record_event(
            board.req,
            hop.train,
            "release_plan",
            order=r.number,
            plan=plan.number,
            reason=d["evidence"],
        )
    revise(plan, state="void", reason=d["evidence"])
    record_event(board.req, plan, "void", reason=d["evidence"])
    revise(r, state="confirmed")

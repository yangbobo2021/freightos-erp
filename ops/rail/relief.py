# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Rank same-carrier continuations and verify the signed proposal against live capacity."""

from dataclasses import dataclass
from datetime import timedelta
from types import SimpleNamespace

from rest_framework.exceptions import ValidationError

from ..access import LEADS, record_event, revise
from ..boards.base import note, option, stamp, suggestions, table
from ..boards.freight import canonical_digest, ensure
from ..controls.registers import independent
from ..planning import seal, unseal
from . import common as c
from . import interruptions as problems
from . import operations as ops
from . import paths
from . import timetable as t
from .marshalling import fingerprint
from .models import RailLoad, RailTrain, TrainWagon

PURPOSE = "rail-relief"


@dataclass
class Manifest:
    issue: object
    cars: list
    hops: list
    loads: list
    stations: list
    work: dict
    earliest: object


def collect(issue):
    ops.may_proceed(issue.train)
    stop = issue.call
    cars = list(
        issue.affected_slots.select_related("slot__wagon__owner", "last__station").order_by(
            "slot__position"
        )
    )
    ensure(cars and issue.kind in problems.ISOLATE, "未找到待改配的车辆。")
    for x in cars:
        w = x.slot.wagon
        ensure(
            x.slot.state in problems.HELD and w.station_id == stop.station_id,
            w.serial + " · 车辆未就位。",
        )
    hops = list(
        issue.affected_hops.select_related(
            "hop__plan__order__shipment", "last__station", "first"
        ).order_by("pk")
    )
    loads = [v for h in hops for v in ops.lots(h.hop)]
    ensure(
        all(h.hop.state == "held" for h in hops) and all(x.state == "held" for x in loads),
        "货物已重新安排。",
    )
    stations = [
        s.station_id for s in t.calls(issue.train)[stop.seq - 1 : max(v.last.seq for v in cars)]
    ]
    work = t.other_work([v.slot.wagon_id for v in cars], issue.train)
    earliest = max(issue.expected, problems.last_time(issue)) + timedelta(
        minutes=stop.station.transfer
    )
    return Manifest(issue, cars, hops, loads, stations, work, earliest)


def candidates(m, train_id):
    issue = m.issue
    q = RailTrain.objects.filter(
        workspace=issue.workspace,
        state="open",
        carrier=issue.train.carrier,
        origin=issue.call.station,
        gauge=issue.train.gauge,
        departs__gte=m.earliest,
    ).exclude(pk=issue.train_id)
    if train_id:
        q = q.filter(pk=train_id)
    return q.select_related("carrier").order_by("departs", "pk")


def evaluate(m, train):
    issue = m.issue
    calls = t.calls(train)
    t.path_ready(train, calls)
    count = len(m.stations)
    ensure([x.station_id for x in calls[:count]] == m.stations, "原后续区间与站序必须一致。")
    ensure(calls[0].start >= m.earliest, "交接余量不足。")
    if issue.kind == "miss":
        ensure(calls[0].cutoff and calls[0].cutoff >= problems.last_time(issue), "已过接货截单。")
    existing = t.lineup(train)
    used = {x.position for x in existing}
    available = (n for n in range(1, 10000) if n not in used)
    taken = {x.wagon_id for x in existing}
    proposals = {}
    checks = []
    for item in m.cars:
        slot = item.slot
        position = next(available, None)
        ensure(position and slot.wagon_id not in taken, "缺少独立车位。")
        last = calls[item.last.seq - issue.call.seq]
        x = TrainWagon(
            pk=-slot.pk,
            workspace=issue.workspace,
            train=train,
            wagon=slot.wagon,
            reserve=slot.reserve,
            method="relief",
            position=position,
            first=calls[0],
            last=last,
        )
        other = m.work[x.wagon_id]
        t.vehicle(train, x, other)
        proposals[slot.pk] = x
        checks.append([slot.pk, slot.version, position, last.pk, fingerprint(x, other)])
    charged = t.charged(train)
    current = RailLoad.objects.filter(hop__train=train, hop__first__seq__lt=count).exclude(
        state="void"
    )
    if current.exists():
        ensure(
            not current.filter(lot__order__service="train").exists()
            and not any(i.hop.plan.order.service == "train" for i in m.hops),
            "整列服务不能与其他货物合并。",
        )
    for x in m.loads:
        ensure(
            x.slot_id in proposals and set(x.lot.categories) <= set(train.categories),
            "货物或适用货类不符。",
        )
        final = x.hop.last.seq - issue.call.seq
        for i in range(1, final + 1):
            charged[-x.slot_id, i] += x.lot.gross
        checks.append([x.pk, x.version, x.lot_id, x.lot.version, x.hop.version])
    t.sectors(calls, [*existing, *proposals.values()], charged, validate=True)
    rides = []
    for affected in m.hops:
        hop = affected.hop
        end = calls[affected.last.seq - issue.call.seq]
        ensure(end.drop, "原卸货站不可卸货。")
        ensure(not hop.plan.hops.filter(train=train).exists(), "本委托已占用该班列的其他承运段。")
        if issue.kind == "miss":
            ensure(calls[0].end >= hop.plan.order.ready, "不满足就绪时限。")
            if hop.seq > 1:
                prev = hop.plan.hops.get(seq=hop.seq - 1)
                ensure(
                    prev.state == "done"
                    and prev.unloaded_at + timedelta(minutes=calls[0].station.transfer)
                    <= calls[0].end,
                    "上段尚未交清或来不及接续。",
                )
        rides.append(paths.Ride(train, calls[0], end))
    series = paths.history(issue, [rides]) if rides else {}
    projection = paths.analysis(rides, series)
    risk = []
    for item, ride, history in zip(m.hops, rides, projection, strict=True):
        target, onward = problems.deadline(item.hop)
        margin = int((target - ride.last.start).total_seconds() // 60)
        ensure(not onward or margin >= 0, "与后段交接时刻冲突。")
        risk.append(
            dict(
                order=item.hop.plan.order.number,
                arrival=ride.last.start.isoformat(),
                station=ride.last.station.code,
                buffer=margin,
                onward=onward,
                **history,
            )
        )
    losses = sum(max(0, (x["p80"] or 0) - x["buffer"]) for x in risk)
    unknown = sum(x["p80"] is None for x in risk)
    end = calls[count - 1].start
    rank = (losses, unknown, end, train.pk)
    info = dict(
        train=train.pk,
        service=train.service,
        arrives=end.isoformat(),
        projection=risk,
        positions=[dict(wagon=x.wagon.serial, position=x.position) for x in proposals.values()],
    )
    digest = canonical_digest(
        info, checks, train.version, [[s.pk, s.version, s.station.version] for s in calls]
    )
    return SimpleNamespace(
        train=train, calls=calls, rows=proposals, rank=rank, info=info, digest=digest
    )


def risk_table(rows):
    return table(
        "接续与期限|Connections and deadlines",
        [
            "委托|Order",
            "到站|Arrival",
            "预计时间|Planned",
            "下班|Onward",
            "余量 分|Slack min",
            "样本|Samples",
            "晚点 P80 分|Delay p80 min",
        ],
        [
            [
                v["order"],
                v["station"],
                stamp(v["arrival"]),
                v["onward"],
                v["buffer"],
                v["n"],
                v["p80"],
            ]
            for v in rows
        ],
    )


def preview(board, issue, d):
    m = collect(issue)
    limit = d["train"]
    trains = list(candidates(m, limit.pk if limit else None)[:61])
    more = len(trains) > 60
    found = []
    for train in trains[:60]:
        try:
            found.append(evaluate(m, train))
        except ValidationError:
            if limit:
                raise
    ensure(
        found,
        "未找到符合原区间和车辆限制的开放班列。请核对车辆位置、后程安排、接续时刻和运力，或指定替代班列重试。",
    )
    options = []
    for result in sorted(found, key=lambda a: a.rank)[:5]:
        train = result.train
        token = seal(board, issue, PURPOSE, dict(train=train.pk, digest=result.digest))
        options.append(
            option(
                train.service + " · " + train.number,
                f"预计缺口 {result.rank[0]} 分 · 样本不足 {result.rank[1]} 票|Projected gaps {result.rank[0]} min · Limited data on {result.rank[1]} orders",
                dict(snapshot=token),
                [
                    table(
                        "替代班列|Relief service",
                        [
                            "车次|Service",
                            "开车|Departure",
                            "末次交还站|Last detach station",
                            "预计抵达|Arrival",
                        ],
                        [
                            [
                                c.train(train),
                                stamp(train.departs),
                                c.station(result.calls[len(m.stations) - 1].station),
                                stamp(result.info["arrives"]),
                            ]
                        ],
                    ),
                    table(
                        "继续使用原车|Keep original wagons",
                        ["车辆|Wagon", "新车序|New position", "交还站|Detach at"],
                        [
                            [c.wagon(x.wagon), x.position, c.station(x.last.station)]
                            for x in result.rows.values()
                        ],
                    ),
                    risk_table(result.info["projection"]),
                ],
            )
        )
    messages = (
        [
            note(
                "已按计划开车时间比较前 60 趟可用班列，可指定车次缩小范围。|First 60 services by departure searched. Pin another service to narrow scope.",
                "warn",
            )
        ]
        if more
        else []
    )
    approve = board.req.member.role in LEADS and board.req.member.pk != issue.author_id
    if not approve:
        messages.append(
            note(
                "由未登记这次异常的主管独立核实改配。|A different supervisor must confirm this change."
            )
        )
    return suggestions(
        "reassign" if approve else "",
        options,
        "同承运方、同站序和同车皮。优先减少预计缺口，样本少于 5 次只使用时刻表。|Same carrier, stops and wagons. Minimise expected shortfalls. Timetable only below five samples.",
        messages,
    )


def reassign(board, issue, d):
    independent(board, issue)
    params = unseal(board, issue, PURPOSE, d["snapshot"])
    m = collect(issue)
    train = candidates(m, params["train"]).first()
    ensure(train, "原班列已不可用，请重新比较。")
    result = evaluate(m, train)
    ensure(result.digest == params["digest"], "开行资料、历史样本或车皮占用已变，请重新比较。")
    ensure(d["at"] <= result.calls[0].start, "核准晚于班列开始时间。")
    if issue.kind == "miss":
        ensure(d["at"] <= result.calls[0].cutoff, "改配回执晚于接货截单。")
    active = issue.kind == "split"
    problems.finish(
        board, issue, d, train, authority=d["authority"], plan=result.info, summary=result.digest
    )
    for item in m.cars:
        original = item.slot
        x = result.rows[original.pk]
        x.pk = None
        x.actor = board.req.member
        x.evidence = d["evidence"]
        x.criteria = dict(issue=issue.number, original=original.pk)
        x.save(force_insert=True)
        revise(item, replacement=x)
        revise(original, state="separated" if active else "replaced")
        record_event(
            board.req, x, "relief", x.wagon.serial, issue=issue.number, old_slot=original.pk
        )
    for x in m.loads:
        revise(x, slot=result.rows[x.slot_id], state="moving" if active else "planned")
    for item in m.hops:
        h = item.hop
        revise(
            h,
            train=train,
            first=result.calls[0],
            last=result.calls[item.last.seq - issue.call.seq],
            state="moving" if active else "planned",
        )
        revise(h.plan.order)
        record_event(
            board.req,
            h.plan.order,
            "relief",
            original=issue.train.number,
            train=train.number,
            issue=issue.number,
        )
    t.sectors(result.calls, t.lineup(train), validate=True)
    for service in (issue.train, train):
        revise(service)
        record_event(board.req, service, "reassign", issue=issue.number, authority=d["authority"])

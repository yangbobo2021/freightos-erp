# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Transit warehouse custody by waybill, not catalog inventory."""

from collections import defaultdict
from decimal import Decimal

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..dossiers.common import chronological
from ..hubs.common import current
from .identifiers import check_plate, scan_plate
from .models import Relay, RelayEvent, RelayPiece, StockPosition, Warehouse

SLUG = "relay"
PIECES = "relay-packages"
END = ("split", "sent", "void")
ACTIVE = ("stored", "staged", "hold", "loaded")
REL = (
    "relay__passage__plan__shipment",
    "relay__warehouse",
    "bin__warehouse",
    "outbound__run",
    "mark",
)


def facility(p):
    return Warehouse.objects.filter(station_id=p.run.end_id, kind="station").first()


def onward(p):
    return next((x for x in current(p.plan) if x.leg.sequence == p.leg.sequence + 1), None)


def onboard(board, p):
    w = facility(p)
    if not w or not p.forwarded:
        return None
    r = board.add(Relay, "TW", warehouse=w, passage=p, last_at=p.released_at)
    request_action(
        board.req,
        route(SLUG, r.pk),
        "transit-store",
        p.plan.shipment.number + " · 中转入账与下程装载",
        shipment=p.plan.shipment,
    )
    record_event(board.req, r, "relay_expected", source=p.plan.number, count=p.forwarded)
    return r


def live(r):
    return r.pieces.exclude(state__in=("split", "void")).select_related(
        "bin", "outbound__run", "mark"
    )


def occupancy(b):
    stored = b.relayed.filter(state__in=ACTIVE)
    mass = cube = Decimal(0)
    owners = set()
    jobs = set()
    for kg, m3, owner, job in stored.values_list(
        "weight",
        "volume",
        "relay__passage__plan__shipment__customer_id",
        "relay__passage__plan__shipment_id",
    ):
        mass += kg
        cube += m3
        owners.add(owner)
        jobs.add(job)
    return mass, cube, owners, jobs


def fits(r, b, weight, volume):
    job = r.passage.plan.shipment
    ensure(
        r.warehouse_id == b.warehouse_id
        and r.warehouse.state == "open"
        and b.state == "open"
        and b.usage in ("relay", "relay_stage"),
        "请选择本站已开放的中转货位。",
    )
    mass, cube, owners, jobs = occupancy(b)
    ensure(not b.owner_id or b.owner_id == job.customer_id, "专属货位的客户不符。")
    ensure(b.mixed or not owners.difference({job.customer_id}), "货位不允许混放货主。")
    ensure(len(jobs | {job.pk}) <= b.max_skus, "中转位的运单数达到上限。")
    ensure(mass + weight <= b.weight and cube + volume <= b.volume, "中转货位容量不足。")
    cargo = list(job.cargo_lines.filter(void_reason=""))
    categories = {x.category for x in cargo} | {job.category}
    ensure(not b.categories or categories <= set(b.categories), "货物类别超出中转位范围。")
    for x in cargo:
        if x.temp_min is not None:
            ensure(
                b.low is not None and b.low >= x.temp_min and b.high <= x.temp_max,
                "温控与货位不符。",
            )


def trace(board, x, at, kind, evidence, **changes):
    chronological(at, x.last_at)
    revise(x, last_at=at, **changes)
    board.add(
        RelayEvent,
        piece=x,
        actor=board.req.member,
        bin=x.bin,
        tag=x.tag,
        group=x.group,
        outbound=x.outbound,
        kind=kind,
        at=at,
        evidence=evidence,
    )
    record_event(board.req, x, "relay_" + kind, tag=x.tag, at=at, bin=x.bin.code)


def touch(r, at):
    if r.state == "expected":
        new = "receiving"
    elif r.state == "receiving":
        new = r.state
    elif not live(r).exclude(state="loaded").exists():
        new = "loaded"
    else:
        new = "working"
    revise(r, state=new, last_at=max(at, r.last_at))


def tag(board, code):
    check_plate(code)
    q = RelayPiece.objects.filter(workspace=board.ws, state__in=ACTIVE)
    ensure(
        not q.filter(group=code).exists()
        and not StockPosition.objects.filter(
            workspace=board.ws, plate=code, state="active"
        ).exists(),
        "此标识已用于其他集货或库存。",
    )


def quantity(r):
    totals = [0, Decimal(0), Decimal(0)]
    marks = defaultdict(int)
    for x in live(r):
        totals[0] += x.packages
        totals[1] += x.weight
        totals[2] += x.volume
        marks[x.mark_id] += x.packages
    return totals, marks


def receive(board, r, d):
    p = r.passage
    job = p.plan.shipment
    (count, kg, m3), marks = quantity(r)
    at = d["at"]
    chronological(at, p.released_at)
    for row in d["items"]:
        mark = row["mark"]
        ensure(mark.passage_id == p.pk and not mark.void_reason, "请选择上一段有效的实收批标记。")
        marks[mark.pk] += row["packages"]
        ensure(marks[mark.pk] <= mark.packages, "入账已超过该交接批实收数。")
        count += row["packages"]
        kg += row["weight"]
        m3 += row["volume"]
        ensure(
            count <= p.forwarded and kg <= job.weight and (job.volume is None or m3 <= job.volume),
            "入账超出核准件数、重量或体积。",
        )
        fits(r, row["bin"], row["weight"], row["volume"])
        tag(board, row["tag"])
        x = board.add(RelayPiece, "TP", relay=r, last_at=at, **row)
        trace(board, x, at, "receive", d["evidence"])
    touch(r, at)


def tally(board, r, d):
    p = r.passage
    job = p.plan.shipment
    (count, kg, volume), _ = quantity(r)
    ensure(count == p.forwarded, "实收件数与核准续运不一致。")
    if p.forwarded == job.packages:
        ensure(
            kg == job.weight and (job.volume is None or job.volume == volume),
            "请核对整票申报的件重体积。",
        )
    ensure(not live(r).filter(state="hold").exists(), "中转包件仍有异常。")
    revise(r, state="working", tally=d["evidence"])


def compatible(board, x, plate):
    check_plate(plate)
    q = RelayPiece.objects.filter(workspace=board.ws, state__in=ACTIVE)
    ensure(
        not q.filter(tag=plate).exists()
        and not StockPosition.objects.filter(
            workspace=board.ws, plate=plate, state="active"
        ).exists(),
        "集货容器标识与已用标签冲突。",
    )
    upcoming = onward(x.relay.passage)
    ensure(
        upcoming and upcoming.run.state == "open" and upcoming.state == "reserved",
        "请先核对下程改配。",
    )
    for y in q.filter(group=plate).exclude(pk=x.pk).select_related(*REL):
        upcoming_y = onward(y.relay.passage)
        ensure(
            y.state == "staged"
            and y.bin_id == x.bin_id
            and upcoming_y
            and upcoming_y.run_id == upcoming.run_id,
            "同一集货容器须在同一装载位，发往同一下程。",
        )


def move(board, x, d):
    scan_plate(d["scan"], x.tag)
    b = d["bin"]
    ensure(d["source"] == x.bin.code and d["target"] == b.code, "请核对来源和目标货位。")
    ensure(x.bin_id != b.pk or x.group != d["group"], "货位与容器均未变化。")
    if b.pk != x.bin_id:
        fits(x.relay, b, x.weight, x.volume)
    if d["group"]:
        ensure(b.usage == "relay_stage", "请选择装载位。")
        x.bin = b
        compatible(board, x, d["group"])
    trace(
        board,
        x,
        d["at"],
        "move",
        d["evidence"],
        group=d["group"],
        bin=b,
        state="staged" if b.usage == "relay_stage" else "stored",
    )
    touch(x.relay, d["at"])


def split(board, x, d):
    scan_plate(d["scan"], x.tag)
    ensure(not x.group, "请先解除集货。")
    items = d["items"]
    for field in ("packages", "weight", "volume"):
        ensure(sum(y[field] for y in items) == getattr(x, field), "拆分前后件重体积必须一致。")
    trace(board, x, d["at"], "split", d["evidence"], state="split")
    for row in items:
        tag(board, row["tag"])
        y = board.add(
            RelayPiece,
            "TP",
            relay=x.relay,
            mark=x.mark,
            origin=x,
            bin=x.bin,
            last_at=d["at"],
            state="staged" if x.bin.usage == "relay_stage" else "stored",
            **row,
        )
        trace(board, y, d["at"], "child", d["evidence"])
    touch(x.relay, d["at"])


def load(board, x, d):
    ensure(x.relay.state == "working", "请先完成该票入账核对。")
    scan_plate(d["scan"], x.tag)
    if x.group:
        scan_plate(d["container"], x.group)
        members = RelayPiece.objects.filter(
            workspace=board.ws, group=x.group, state__in=ACTIVE
        ).select_related(*REL)
    else:
        ensure(not d["container"], "该批无集货标记。")
        members = [x]
    affected = {}
    for y in members:
        r = y.relay
        p = onward(r.passage)
        ensure(
            y.state == "staged"
            and y.bin_id == x.bin_id
            and y.bin.state == "open"
            and r.warehouse.state == "open"
            and r.state == "working",
            "请核对待装包件、仓库和集货状态。",
        )
        ensure(
            p
            and p.run.number == d["run"]
            and p.state == "reserved"
            and p.run.state == "open"
            and p.plan.state == "transit",
            "请核实实扫班次与最新续运安排。",
        )
        trace(board, y, d["at"], "load", d["evidence"], outbound=p, state="loaded")
        affected[r.pk] = r
    for r in affected.values():
        touch(r, d["at"])
    x.refresh_from_db()


def unload(board, x, d):
    scan_plate(d["scan"], x.tag)
    if x.group:
        group = RelayPiece.objects.filter(
            workspace=board.ws, group=x.group, state="loaded"
        ).select_related(*REL)
    else:
        group = [x]
    affected = {}
    for y in group:
        ensure(y.outbound.state not in ("sent", "done"), "续运已启运。")
        trace(board, y, d["at"], "unload", d["evidence"], state="staged", outbound=None)
        affected[y.relay_id] = y.relay
    for r in affected.values():
        touch(r, d["at"])
    x.refresh_from_db()


def hold(board, x, d):
    ensure(not x.group, "请先解除集货标识。")
    trace(
        board,
        x,
        d["at"],
        "hold",
        d["evidence"],
        state="hold",
        condition=d["evidence"],
        reported_by=board.req.member,
    )
    request_action(
        board.req,
        route(PIECES, x.pk),
        "relay-issue",
        x.number + " · 核实中转异常",
        shipment=x.relay.passage.plan.shipment,
    )
    touch(x.relay, d["at"])


def release(board, x, d):
    ensure(x.reported_by_id != board.req.member.pk, "请由独立主管核实。")
    trace(
        board,
        x,
        d["at"],
        "resolve",
        d["evidence"],
        state="staged" if x.bin.usage == "relay_stage" else "stored",
    )
    resolve_action(board.req, route(PIECES, x.pk), "relay-issue", d["evidence"])
    touch(x.relay, d["at"])


def hand_over(board, previous, passage, now, reason):
    r = Relay.objects.filter(passage=previous).select_related("warehouse").first()
    if not r:
        return
    ensure(
        r.state == "loaded" and r.warehouse.state == "open" and r.last_at <= now,
        "中转包件尚未全部装载或时间不符。",
    )
    jobs = list(live(r))
    ensure(sum(x.packages for x in jobs) == previous.forwarded, "中转数量与核准件数不一致。")
    for x in jobs:
        ensure(
            x.state == "loaded" and x.outbound_id == passage.pk and x.bin.state == "open",
            "中转仓装载与当前班次不同，请撤载并重新核对。",
        )
        trace(board, x, now, "dispatch", reason, state="sent")
    revise(r, state="sent", forward=passage, last_at=now, completed=now)
    resolve_action(board.req, route(SLUG, r.pk), "transit-store", reason)
    record_event(board.req, r, "transit_dispatched", run=passage.run.number, items=len(jobs))

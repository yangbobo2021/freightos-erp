# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Physical custody and reversals for split claims and partial picks."""

from decimal import Decimal

from django.utils import timezone

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..supply.catalog import check_units
from ..warehouse import common as c
from ..warehouse import holds, ledger
from ..warehouse.identifiers import scan_plate, scan_stock
from ..warehouse.models import StockPosition
from . import service as f
from . import wave_plan as plan
from .models import PickScan, PickTask, PickWave, StockClaim

WAVE_STATES = {
    "open": "待拣|Open",
    "active": "拣选中|Picking",
    "issue": "异常|Issue",
    "closed": "完成|Complete",
    "void": "撤销|Voided",
}
STEP_STATES = {
    "open": "待拣|Open",
    "done": "完成|Picked",
    "issue": "等待复核|Issue",
    "short": "短拣|Short",
    "void": "退拣|Reversed",
}


def steps(wave):
    return wave.steps.select_related(
        "claim__demand__order__sale",
        "claim__demand__order__contract__owner",
        "claim__demand__order__contract__warehouse",
        "claim__demand__product",
        *("claim__position__" + k for k in c.ACTIVE),
    ).order_by("seq")


def progress(board, wave):
    data = list(steps(wave))
    live = [x for x in data if x.state in plan.ACTIVE]
    state = (
        "issue"
        if any(x.state == "issue" for x in live)
        else "active"
        if live and any(x.picked for x in data)
        else "open"
        if live
        else "void"
        if all(x.state == "void" for x in data)
        else "closed"
    )
    revise(wave, state=state)
    path = route(plan.WAVES, wave.pk)
    resolve_action(board.req, path, "wave-pick", state)
    if live:
        due = min(x.claim.demand.order.due for x in live)
        request_action(
            board.req,
            path,
            "wave-pick",
            wave.number + (" · 复核短拣" if state == "issue" else " · 核对拣选"),
            owner=None if state == "issue" else wave.worker,
            due=timezone.localdate(due),
            urgent=state == "issue" or due < timezone.now(),
        )


def launch(board, d):
    facts = plan.checked(d)
    wave = board.add(
        PickWave,
        "WV",
        planner=board.req.member,
        plan=facts,
        **{k: v for k, v in d.items() if k != "order"},
    )
    orders = {}
    for seq, item in enumerate(facts["steps"], 1):
        claim = StockClaim.objects.select_related("demand__order").get(
            workspace=board.ws, pk=item["claim"]
        )
        orders[claim.demand.order_id] = claim.demand.order
        n = Decimal(item["quantity"])
        if n < claim.quantity:
            remainder = claim.quantity - n
            revise(claim, quantity=n)
            board.add(
                StockClaim,
                demand=claim.demand,
                plan=claim.plan,
                position=claim.position,
                quantity=remainder,
            )
        board.add(PickTask, wave=wave, claim=claim, seq=seq, quantity=n)
    for order in orders.values():
        f.set_status(board, order)
        record_event(board.req, order, "assign_wave", wave=wave.number)
    progress(board, wave)
    return wave


def own(board, wave):
    ensure(board.req.member == wave.worker and wave.worker.active, "请由已指派的拣选员扫码。")


def confirm(board, wave, d):
    own(board, wave)
    step = d["step"]
    claim = step.claim
    line = claim.demand
    r = line.order
    f.check_order(r)
    pos = ledger.current(board, claim.position)
    claim.position = pos
    n = d["quantity"]
    p = line.product
    at = d["at"]
    ensure(pos.bin.code == d["bin"] and wave.pack.code == d["target"], "拣货位或包装位有误。")
    ensure(pos.plate == d["plate"], "请核对来源托盘。")
    scan_stock(pos, d["scan"])
    ensure(
        plan.stock_ok(claim, at, step.picked) and plan.stock_ok(claim, timezone.now(), step.picked),
        "批次、有效期或预留已变。",
    )
    ensure(step.picked + n <= step.quantity, "超过待拣量。")
    ensure(not line.cases or n % p.multiple == 0, "按整包装拣选。")
    check_units(p, n)
    if wave.steps.filter(state="open", seq__lt=step.seq).exists():
        ensure(d["deviation"], "跳过路线顺序时请登记原因。")
    tote = d["tote"]
    existing = StockPosition.objects.filter(workspace=board.ws, plate=tote, state="active")
    if existing.exists():
        allowed = r.scans.filter(reversal=None).values_list("position_id", flat=True)
        ensure(not existing.exclude(pk__in=allowed).exists(), "周转箱已被其他订单或货物占用。")
    event = ledger.begin(board, wave.contract, "pick", at, d["evidence"], plan.WAVES, wave)
    dest = ledger.relocate(
        board, event, pos, wave.pack, n, consume=True, condition="picked", plate=tote
    )
    board.add(
        PickScan,
        step=step,
        position=dest,
        order=r,
        quantity=n,
        event=event,
        scan=d["scan"],
        deviation=d["deviation"],
    )
    complete = step.picked + n == step.quantity
    revise(step, picked=step.picked + n, state="done" if complete else "open")
    if complete:
        revise(claim, state="picked")
    f.set_status(board, r)
    progress(board, wave)


def decide(board, wave, d):
    step = d["step"]
    r = step.claim.demand.order
    if d["decision"] == "retry":
        revise(step, state="open", decision=d["evidence"])
    else:
        remain = step.quantity - step.picked
        claim = step.claim
        item = claim.demand
        event = ledger.begin(
            board, wave.contract, "unreserve", timezone.now(), d["evidence"], plan.WAVES, wave
        )
        pos = ledger.commit(board, event, claim.position, -remain)
        if step.picked:
            revise(claim, quantity=step.picked, state="picked")
            board.add(
                StockClaim,
                demand=item,
                plan=claim.plan,
                position=pos,
                quantity=remain,
                state="released",
                reason=d["evidence"],
            )
        else:
            revise(claim, state="released", reason=d["evidence"])
        revise(item, allocated=item.allocated - remain)
        _, hold = holds.apply(
            board,
            pos.lot,
            dict(scope="lot", reference=f"{wave.number}-PICK-{step.pk}", evidence=step.issue),
        )
        revise(step, state="short", decision=d["evidence"], hold=hold)
    f.set_status(board, r)
    progress(board, wave)


def cancel(board, wave, d):
    ensure(
        not wave.steps.exclude(state="open").exists()
        and not wave.steps.filter(picked__gt=0).exists(),
        "已发生拣选或异常，请先核实实物。",
    )
    orders = {}
    for step in steps(wave):
        order = step.claim.demand.order
        orders[order.pk] = order
        revise(step, state="void", decision=d["evidence"])
    for order in orders.values():
        f.set_status(board, order)
    progress(board, wave)


def scans(order):
    return (
        order.scans.filter(reversal=None)
        .select_related(
            "event", "step__claim__demand__product", *("position__" + k for k in c.ACTIVE)
        )
        .order_by("pk")
    )


def reverse(board, r, d):
    ensure(r.state in ("partial", "reserved", "picked", "waved"), "请核对出货状态。")
    pending = {s.pk: s for s in scans(r)}
    ensure(pending and not any(x.packed for x in pending.values()), "存在包装实绩，不能直接退拣。")
    event = ledger.begin(board, r.contract, "unpick", d["at"], d["evidence"], f.OUT, r)
    for row in d["items"]:
        s = pending.pop(row["receipt"].pk, None)
        ensure(s and s.quantity == row["quantity"], "每笔拣选实绩须完整核对一次。")
        scan_plate(row["tote"], s.position.plate)
        scan_stock(s.position, row["scan"])
        b = row["target"]
        ensure(b.code == row["bin"], "请核对回库位。")
        ledger.relocate(
            board, event, s.position, b, s.quantity, condition="free", plate=row["plate"]
        )
        from ..warehouse.rent_service import touch

        touch(board, r.contract, s.event.at)
        revise(s, reversal=event)
    ensure(not pending, "退拣须核对全部实绩。")
    waves = {}
    for step in PickTask.objects.filter(
        claim__demand__order=r, state__in=(*plan.ACTIVE, "done", "short")
    ).select_related("wave", "claim"):
        ensure(step.state != "issue", "请先复核异常。")
        waves[step.wave_id] = step.wave
        revise(step, state="void", decision=d["evidence"])
    for claim in f.claims(r).exclude(state="released"):
        if claim.state == "reserved":
            picked = sum(claim.steps.values_list("picked", flat=True))
            if claim.quantity > picked:
                ledger.commit(board, event, claim.position, picked - claim.quantity)
        revise(claim, state="released", reason=d["evidence"])
    for line in f.demands(r):
        revise(line, allocated=0)
    for wave in waves.values():
        progress(board, wave)
    f.set_status(board, r)

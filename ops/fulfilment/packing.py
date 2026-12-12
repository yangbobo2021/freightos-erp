# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Place, seal and move cartons with a physical journal and a scan history."""

from collections import Counter

from ..access import record_event, revise
from ..boards.freight import ensure, rounded
from ..dossiers.common import chronological
from ..warehouse import common as c
from ..warehouse import ledger
from ..warehouse.identifiers import scan_plate, scan_stock
from ..warehouse.models import StockPosition
from . import carton_plan as plan
from . import service as f
from .models import CaseScan, DeliveryAction

LABELS = {
    "pack": "装箱|Pack",
    "unpack": "撤装|Unpack",
    "seal": "封箱|Seal",
    "open": "拆封|Reopen",
    "stage": "集货|Stage",
    "unstage": "退回包装位|Return to packing",
    "approve": "复核通过|Approved",
    "reject": "退回核对|Rejected",
    "revoke": "撤回放行|Release withdrawn",
    "load": "装载|Load",
    "unload": "撤载|Unload",
    "ship": "出库|Dispatch",
    "deliver": "签收|Delivery",
}


def boxes(r):
    return (
        r.cartons.filter(plan__state="active")
        .select_related("box", "station", "staged", "sealed_by__user")
        .order_by("seq")
    )


def track(req, r, key, at, evidence, ref="", *, carton=None, event=None):
    DeliveryAction.objects.create(
        workspace=r.workspace,
        order=r,
        carton=carton,
        actor=req.member,
        at=at,
        action=key,
        evidence=evidence,
        reference=ref,
        event=event,
    )
    record_event(
        req,
        r,
        "shipping_" + key,
        at=at,
        carton=carton.number if carton else "",
        reference=ref,
        evidence=evidence,
    )


def update(board, box, key, d, ref="", event=None, **kwargs):
    r = box.order
    revise(box, last_at=d["at"], **kwargs)
    state = r.state
    if r.state not in ("ready", "sent", "delivered"):
        states = set(boxes(r).values_list("state", flat=True))
        state = (
            "review"
            if states == {"staged"}
            else "packed"
            if states.issubset({"sealed", "staged"})
            else "packing"
        )
    changed = r.state != state
    revise(r, state=state)
    if changed:
        f.tasks(board.req, r)
    track(board.req, r, key, d["at"], d["evidence"], ref, carton=box, event=event)


def start(box, d, *, undo=False):
    r = box.order
    ensure(box.plan.state == "active" and box.number == d["carton"], "箱码与当前方案不符。")
    if not undo:
        f.check_order(r)
        ensure(box.box.state == "active", "包装规格已停用，请重新核对。")
    chronological(d["at"], box.last_at)
    c.applicable(r.contract, d["at"])


def fill(board, box, d):
    start(box, d)
    row = d["item"]
    r = box.order
    scan = row.scan
    pos = ledger.current(board, scan.position)
    line = scan.step.claim.demand
    plan.safe(r, pos, line, d["at"])
    ensure(row.rule.state == "active" and pos.condition == "picked", "请先核对装箱规则和待装货物。")
    scan_plate(d["tote"], pos.plate)
    scan_stock(pos, d["scan"])
    n = d["quantity"]
    ensure(
        row.packed + n <= row.quantity
        and scan.packed + n <= scan.quantity
        and n % row.rule.content == 0,
        "装箱单元或待装数量不符。",
    )
    station = box.station or pos.bin
    ensure(station.code == d["station"] and station.usage == "pack", "包装位有误。")
    existing = StockPosition.objects.filter(workspace=board.ws, plate=box.number, state="active")
    ensure(
        not existing.exclude(
            pk__in=box.items.values_list("position_id", flat=True).exclude(position=None)
        ).exists(),
        "箱码已被占用。",
    )
    evt = ledger.begin(board, r.contract, "pack", d["at"], d["evidence"], plan.CARTONS, box)
    dest = ledger.relocate(board, evt, pos, station, n, plate=box.number, condition="packed")
    revise(row, packed=row.packed + n, position=dest)
    revise(scan, packed=scan.packed + n)
    board.add(CaseScan, line=row, event=evt, actor=board.req.member, scan=d["scan"], quantity=n)
    update(
        board,
        box,
        "pack",
        d,
        ref=f"{pos.plate} · {line.product.sku} × {n}"[:300],
        event=evt,
        state="filling",
        station=station,
    )


def contents(box):
    return box.items.select_related(
        "rule", "scan__step__claim__demand", "scan__position", *("position__" + k for k in c.ACTIVE)
    ).order_by("pk")


def verify(box, at):
    ensure(box.box.state == "active", "包装规格已停用，退回核实。")
    pending = Counter()
    for x in contents(box):
        ensure(
            x.position and x.packed == x.quantity and x.rule.state == "active",
            "包装规则变更或实装数量未齐。",
        )
        p = x.position
        plan.safe(box.order, p, x.scan.step.claim.demand, at)
        ensure(
            p.plate == box.number
            and p.condition == "packed"
            and p.bin_id == (box.staged_id or box.station_id),
            "实物位置与箱码不符。",
        )
        pending[p.pk] += x.packed
    actual = dict(
        StockPosition.objects.filter(
            workspace=box.workspace, plate=box.number, state="active"
        ).values_list("pk", "quantity")
    )
    ensure(actual and dict(pending) == actual, "箱内库存及实装记录不一致。")
    return actual


def seal(board, box, d):
    start(box, d)
    verify(box, d["at"])
    ensure(box.box.tare < d["actual"] <= box.box.limit, "称重必须大于皮重且不超过限重。")
    ensure(d["actual"] == rounded(box.weight) or d["gap"], "称重与预计不同，请说明原因。")
    ensure(
        not boxes(box.order).exclude(pk=box.pk).filter(seal=d["seal"]).exists(),
        "同一指令的封识不得重复。",
    )
    update(
        board,
        box,
        "seal",
        d,
        ref=f"{d['seal']} · {d['actual']} kg",
        state="sealed",
        seal=d["seal"],
        actual=d["actual"],
        sealed_by=board.req.member,
        gap=d["gap"],
    )


def reopen(board, box, d):
    start(box, d, undo=True)
    ensure(box.seal == d["seal"], "封识不符。")
    update(
        board,
        box,
        "open",
        d,
        ref=box.seal,
        state="filling",
        seal="",
        actual=None,
        sealed_by=None,
        gap="",
    )


def empty(board, box, d):
    start(box, d, undo=True)
    pending = {x.pk: x for x in contents(box).filter(packed__gt=0)}
    ensure(pending, "无实装明细。")
    event = ledger.begin(
        board, box.order.contract, "unpack", d["at"], d["evidence"], plan.CARTONS, box
    )
    for row in d["items"]:
        item = pending.pop(row["item"].pk, None)
        ensure(item and item.packed == row["quantity"], "请逐行复核全部实装数量。")
        scan = item.scan
        source = scan.position
        scan_plate(row["tote"], source.plate)
        scan_stock(item.position, row["scan"])
        ensure(source.bin.code == row["bin"], "原包装位不符。")
        in_use = StockPosition.objects.filter(
            workspace=board.ws, state="active", plate=source.plate
        )
        permitted = box.order.scans.filter(reversal=None).values_list("position_id", flat=True)
        ensure(not in_use.exclude(pk__in=permitted).exists(), "来源周转箱已被占用。")
        dest = ledger.relocate(
            board,
            event,
            item.position,
            source.bin,
            item.packed,
            condition="picked",
            plate=source.plate,
        )
        ensure(dest.pk == source.pk, "请复核来源库存。")
        revise(scan, packed=scan.packed - item.packed)
        revise(item, packed=0, position=None)
        from ..warehouse.rent_service import touch

        for occurrence in item.fills.filter(voided=None).select_related("event"):
            touch(board, box.order.contract, occurrence.event.at)
            revise(occurrence, voided=event)
    ensure(not pending, "须整箱核对后撤装。")
    update(board, box, "unpack", d, event=event, state="open", station=None)


def stage(board, box, d, undo=False):
    start(box, d, undo=undo)
    ensure(box.seal == d["seal"], "集货封识不符。")
    ensure(box.order.state not in ("ready", "sent", "delivered"), "请先撤销放行。")
    source = box.staged if undo else box.station
    target = box.station if undo else d["stage"]
    ensure(source.code == d["source"] and target.code == d["target"], "请核实来源和目的货位。")
    if not undo:
        amounts = verify(box, d["at"])
    else:
        amounts = Counter()
        for row in contents(box):
            amounts[row.position_id] += row.packed
    key = "unstage" if undo else "stage"
    event = ledger.begin(board, box.order.contract, key, d["at"], d["evidence"], plan.CARTONS, box)
    all_lines = {}
    for key_id, n in amounts.items():
        p = ledger.current(board, key_id)
        ensure(
            p.bin_id == source.pk and p.plate == box.number and p.quantity == n, "箱内库存有变。"
        )
        ledger.post(board, event, p, -n)
        all_lines[key_id] = p
    targets = {}
    for k, p in all_lines.items():
        n = amounts[k]
        ledger.target_bin(box.order.contract, target, p.lot.product, n, "packed", box.number)
        dest = ledger.position(board, event, p.lot, target, "packed", box.number)
        ledger.post(board, event, dest, n)
        ledger.adjust_lot(p.lot, event, ledger.ZERO)
        targets[k] = dest
    for item in contents(box):
        revise(item, position=targets[item.position_id])
    update(
        board,
        box,
        key,
        d,
        ref=f"{source.code} → {target.code}",
        event=event,
        state="sealed" if undo else "staged",
        staged=None if undo else target,
    )

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Scanned moves. All positions on a handling unit leave before any enter."""

from ..access import record_event
from ..boards.base import command
from ..boards.forms import instant, proof, ref, scan, text
from ..boards.freight import ensure, qty
from . import common as c
from . import ledger
from .identifiers import scan_plate, scan_stock
from .models import StockPosition

FROM = scan("source", "原货位扫描|Scan source", 60)
TARGET = ref(
    "destination",
    "移往货位|Destination",
    c.bins("reserve", "pick", "cross", warehouse=lambda r: r.bin.warehouse),
)
TO = scan("target", "目标货位扫描|Scan destination", 60)
AT = instant("at", "完成时间|Completed")
CODE = scan("scan", "实扫库存号、商品或序列标识|Scan label, SKU or serial", 180)


def stored(p):
    return p.state == "active" and p.condition == "free" and p.bin.usage in c.PICKABLE


def available(p):
    ensure(
        stored(p)
        and p.lot.state == "active"
        and p.bin.state == "open"
        and not p.locked
        and not p.reserved,
        "仅可移动未锁定、未分配的在库合格品。",
    )
    if p.lot.bond_id:
        ensure(not p.lot.bond.hold and p.lot.bond.state == "active", "请核对监管状态。")


def check_labels(p, d):
    ensure(
        p.bin.code == d["source"] and d["destination"].code == d["target"],
        "实际货位与系统指令不符。",
    )


def log(board, event, d):
    record_event(
        board.req,
        event,
        "scanned_move",
        origin=d["source"],
        destination=d["target"],
        scan=d["scan"],
    )


def group_move(board, p, d):
    check_labels(p, d)
    scan_plate(d["scan"], p.plate)
    target = d["destination"]
    ensure(p.bin_id != target.pk, "请核对目标货位。")
    contract = p.lot.contract
    c.applicable(contract, d["at"])
    lines = list(
        StockPosition.objects.filter(workspace=board.ws, plate=p.plate, state="active")
        .select_related(*c.ACTIVE)
        .order_by("pk")
    )
    ensure(any(x == p for x in lines), "原托盘已移动。")
    event = ledger.begin(board, contract, "move", d["at"], d["evidence"], c.STOCK, p)
    moved = []
    for x in lines:
        available(x)
        ensure(
            x.bin_id == p.bin_id and x.lot.contract_id == contract.pk, "容器有跨位或跨货主记录。"
        )
        moved.append((x, x.quantity))
        ledger.post(board, event, x, -x.quantity)
    # Place after the last debit, otherwise the same label would be in two bins.
    for x, n in moved:
        ledger.target_bin(contract, target, x.lot.product, n, x.condition, p.plate)
        dest = ledger.position(board, event, x.lot, target, x.condition, p.plate)
        ledger.post(board, event, dest, n)
        ledger.adjust_lot(x.lot, event, ledger.ZERO)
    log(board, event, d)
    return c.EVENTS, event


class MovementCommands(c.StockBoard):
    @command(
        "move",
        "扫码移位|Move stock",
        [
            FROM,
            CODE,
            TARGET,
            TO,
            qty(),
            text("plate", "目标标签（留空为散件）|New plate (blank for loose)", 80, False),
            AT,
            proof(),
        ],
        when=stored,
        style="primary",
    )
    def move(self, p, d):
        available(p)
        check_labels(p, d)
        scan_stock(p, d["scan"])
        contract = p.lot.contract
        c.applicable(contract, d["at"])
        event = ledger.begin(self, contract, "move", d["at"], d["evidence"], c.STOCK, p)
        result = ledger.relocate(self, event, p, d["destination"], d["quantity"], plate=d["plate"])
        log(self, event, d)
        return result

    @command(
        "pallet",
        "整托移位|Move handling unit",
        [FROM, scan("scan", "扫描托盘或容器码|Scan plate", 120), TARGET, TO, AT, proof()],
        when=lambda p: stored(p) and bool(p.plate),
    )
    def pallet(self, p, d):
        return group_move(self, p, d)

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Shared warehouse roles, business vocabularies and tenant-scoped selectors."""

from zoneinfo import ZoneInfo

from django.utils import timezone

from ..access import LEADS
from ..boards.base import Board, external, label, link
from ..boards.forms import Lookup, day, text
from ..boards.freight import amount_text as num
from ..boards.freight import ensure
from ..models import Role
from .models import Bin, StockPosition, StorageContract, Warehouse

HOUSES = "warehouses"
TERMS = "storage-contracts"
BINS = "bins"
LOTS = "stock-lots"
STOCK = "inventory"
EVENTS = "stock-ledger"
OPENINGS = "stock-opening"
PICKABLE = ("reserve", "pick", "cross")
STORE = (*LEADS, Role.WAREHOUSE)
INSPECT = (*STORE, Role.AUDITOR, Role.OPS, Role.SERVICE, Role.CUSTOMS, Role.DISPATCH)
TYPES = {
    "contract": "合同仓|Contract",
    "distribution": "配送中心|Distribution",
    "station": "中转仓|Transit",
    "dark": "前置仓|Local fulfilment",
    "bonded": "监管仓|Bonded",
    "combined": "普保共仓|Mixed bonded and free",
}
USES = {
    "receive": "收货|Receiving",
    "check": "质检|Inspection",
    "reserve": "储备|Reserve storage",
    "pick": "拣选|Forward pick",
    "cross": "越库|Cross-dock",
    "pack": "包装|Packing",
    "stage": "待发|Staging",
    "returns": "退货|Returns",
    "value": "加工|Assembly",
    "hold": "隔离|Quarantine",
    "transit": "在途|Transfer",
    "relay": "中转位|Transit warehouse",
    "relay_stage": "中转装载位|Transit staging",
}
POLICIES = {
    "fefo": "先到期先出|First expiry first out",
    "fifo": "先进先出|First in first out",
    "lifo": "后进先出|Last in first out",
}
CONDITIONS = {
    "free": "合格|Available",
    "qa": "待检|Quality review",
    "hold": "隔离|Held",
    "damage": "残损|Damaged",
    "return": "待处置|Returned",
    "picked": "已拣|Picked",
    "packed": "已包装|Packed",
    "transit": "在途|In transit",
    "work": "加工中|In process",
}
HOLDS = {
    "free": "合格|Available",
    "qa": "待检|Quality review",
    "hold": "隔离|Held",
    "damage": "残损|Damaged",
}
OPENS = {"open": "开放|Open", "blocked": "停用|Blocked"}
KINDS = {
    "opening": "期初|Opening",
    "receive": "收货|Receipt",
    "inspect": "检验|Quality",
    "putaway": "上架|Putaway",
    "move": "移库|Relocation",
    "hold": "冻结|Hold",
    "release": "解冻|Release",
    "allocate": "分配|Allocation",
    "unreserve": "解除占用|Unreserve",
    "pick": "拣货|Pick",
    "unpick": "退拣|Return picked stock",
    "pack": "包装|Pack",
    "unpack": "撤装|Unpack",
    "stage": "集货|Stage",
    "unstage": "撤回集货|Return to packing",
    "ship": "发货|Dispatch",
    "adjust": "盘点调整|Count adjustment",
    "transfer": "调出|Transfer out",
    "bond-exit": "监管出区|Supervised exit",
    "arrive": "调入|Transfer in",
    "return": "退货|Return",
    "dispose": "处置|Disposal",
    "replenish": "补货|Replenishment",
    "issue-kit": "加工领料|Issue for processing",
    "return-kit": "撤回领料|Reverse processing issue",
    "service": "增值加工|Value-added processing",
    "assemble": "组装|Assembly",
    "split": "拆解|Disassembly",
    "cross": "越库|Cross-dock",
}


class StockBoard(Board):
    module = "stock"
    read = INSPECT
    write = STORE

    def perform(self, cmd, obj):
        from .replenish import flush

        result = super().perform(cmd, obj)
        if not cmd.preview:
            flush(self)
        return result


def today(house, at=None):
    return timezone.localdate(at, timezone=ZoneInfo(house.zone))


def in_scope(contract, at=None):
    day = today(contract.warehouse, at)
    return (
        contract.state == "active"
        and contract.warehouse.state == "open"
        and contract.owner.active
        and contract.start <= day
        and (contract.end is None or day <= contract.end)
    )


def applicable(contract, at=None):
    ensure(in_scope(contract, at), "请核对仓库、货主状态和合同期限。")


def usable(pos, at=None, *, pick=True, allow_reserved=False, supervised=False):
    lot = pos.lot
    c = lot.contract
    if (
        not in_scope(c, at)
        or pos.state != "active"
        or pos.bin.state != "open"
        or pos.bin.counting
        or pos.bin.expected_id
        or pos.locked
        or (not allow_reserved and pos.available <= 0)
    ):
        return False
    if (
        pos.condition != "free"
        or lot.state != "active"
        or lot.product.state != "active"
        or (pick and pos.bin.usage not in PICKABLE)
    ):
        return False
    if lot.bond_id and (lot.bond.hold or lot.bond.state != "active" or (pick and not supervised)):
        return False
    if lot.expiry:
        remaining = (lot.expiry - today(c.warehouse, at)).days
        if remaining < 0 or (pick and remaining < c.min_days):
            return False
    return True


def at_bin(b):
    return link(b, BINS, "code", b.warehouse.code)


def at_site(w):
    return link(w, HOUSES, "code", w.name)


def owner(c):
    return external(c.owner, "customers", "name")


def product(p):
    return link(p, "products", "sku", p.name)


def stock(pos):
    return link(pos, STOCK, "number", pos.plate)


def lot_label(item):
    return link(item, LOTS, "number", item.serial or item.batch)


def condition(pos):
    if pos.lot.state == "hold":
        return label("批次冻结|Lot held", "blocked")
    if pos.bin.expected_id:
        return label("待搬入|Inbound reserved", "held")
    if pos.locked:
        return label("盘点锁定|Counting", "held")
    if pos.bin.state == "blocked":
        return label("库位停用|Bin blocked", "blocked")
    if pos.condition == "free" and pos.lot.expiry and pos.lot.expiry < today(pos.bin.warehouse):
        return label("过期|Expired", "danger")
    return label(CONDITIONS[pos.condition], pos.condition)


def identity(pos):
    return " · ".join(
        x
        for x in [
            pos.number,
            pos.plate,
            pos.bin.warehouse.code,
            pos.bin.code,
            pos.lot.product.sku,
            pos.lot.serial or pos.lot.batch,
            num(pos.quantity),
        ]
        if x
    )


WAREHOUSES = Lookup(
    Warehouse,
    ("name", "number", "code", "place", "gln"),
    lambda x: f"{x.code} · {x.name} · {x.place}",
    {"state": "open"},
)
CONTRACTS = Lookup(
    StorageContract,
    ("warehouse__code", "owner__name", "number", "reference"),
    lambda x: f"{x.warehouse.code} · {x.owner.name} · {x.reference}",
    lambda q, req, obj: q.filter(
        state="active", warehouse__state="open", owner__active=True
    ).select_related("warehouse", "owner"),
)


def bins(*uses, warehouse=None):
    def scope(q, req, obj):
        q = q.filter(state="open", warehouse__state="open").select_related("warehouse")
        if uses:
            q = q.filter(usage__in=uses)
        if warehouse:
            q = q.filter(warehouse=warehouse(obj))
        return q

    return Lookup(
        Bin,
        ("number", "code", "zone", "warehouse__code"),
        lambda x: f"{x.warehouse.code} · {x.code} · {x.zone} · {x.usage}",
        scope,
    )


ACTIVE = (
    "lot__contract__warehouse",
    "lot__contract__owner",
    "lot__product",
    "bin__warehouse",
    "lot__bond",
)
POSITIONS = Lookup(
    StockPosition,
    (
        "number",
        "plate",
        "lot__serial",
        "lot__batch",
        "lot__number",
        "lot__product__sku",
        "bin__code",
    ),
    identity,
    lambda q, req, obj: q.select_related(*ACTIVE).filter(state="active"),
)

TRACK = [
    text("batch", "批号|Lot code", 100, False),
    text("serial", "序列号|Serial number", 100, False),
    day("manufactured", "生产日期|Made on", False),
    day("expiry", "有效至|Expiry", False),
]
PLATE = text(
    "plate",
    "托盘或容器标签|License plate",
    80,
    False,
    hint="内部标识可自由设置，SSCC 请使用 (00) 加十八位数字。|Use (00) and 18 digits for an SSCC, or an internal identifier.",
)

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""All physical changes and commitments use one stock journal under the workspace lock."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from django.db import transaction

from ..access import record_event, revise
from ..boards.freight import ensure
from ..dossiers.common import chronological
from ..movement import Category
from ..supply.catalog import check_units
from ..totals import fixed_totals
from .common import ACTIVE, CONDITIONS, KINDS, applicable, today, usable
from .identifiers import check_plate
from .models import StockEvent, StockLot, StockPosition, StockPosting

ZERO = Decimal(0)
TRACE = ("batch", "serial", "manufactured", "expiry")
STORAGE = ("reserve", "pick", "cross")
LIMIT = Decimal(10) ** 12


@dataclass
class Load:
    weight: Decimal = ZERO
    volume: Decimal = ZERO
    skus: set = field(default_factory=set)
    owners: set = field(default_factory=set)

    def add(self, product, quantity):
        self.weight += quantity * product.weight
        self.volume += quantity * product.volume
        self.skus.add(product.pk)
        self.owners.add(product.owner_id)


def loads(q, by="bin_id"):
    result = defaultdict(Load)
    for pos in q.filter(quantity__gt=0).select_related("lot__product").iterator(chunk_size=500):
        result[getattr(pos, by) if by else None].add(pos.lot.product, pos.quantity)
    return result


def load(q):
    return loads(q, None)[None]


def capacity(b, product, quantity, current):
    ensure(not b.expected_id, "该货位已锁定待搬入。")
    ensure(not b.counting, "该货位正在盘点。")
    ensure(b.state == "open", b.code + " · 货位已停用。")
    ensure(
        (not b.owner_id or b.owner_id == product.owner_id)
        and (b.mixed or not current.owners.difference({product.owner_id})),
        b.code + " · 货位不接受该货主。",
    )
    ensure(not b.categories or product.category in b.categories, b.code + " · 货类不符合货位要求。")
    if product.temperature_min is not None:
        ensure(
            b.low is not None
            and b.low >= product.temperature_min
            and b.high <= product.temperature_max,
            b.code + " · 温控范围超出商品要求。",
        )
    ensure(len(current.skus | {product.pk}) <= b.max_skus, b.code + " · 货位 SKU 种类超过限制。")
    ensure(
        current.weight + quantity * product.weight <= b.weight
        and current.volume + quantity * product.volume <= b.volume,
        b.code + " · 重量或体积超过货位容量。",
    )


def quota(contract, product, quantity, current):
    if contract.weight is not None:
        ensure(
            current.weight + quantity * product.weight <= contract.weight, "超过货主的约定重量。"
        )
    if contract.volume is not None:
        ensure(
            current.volume + quantity * product.volume <= contract.volume, "超过货主的约定体积。"
        )


def trace(product, quantity, details, at, house, *, allow_expired=False, serials=None):
    batch = details.get("batch", "")
    serial = details.get("serial", "")
    made = details.get("manufactured")
    expiry = details.get("expiry")
    ensure(0 < quantity < LIMIT, "请核对数量范围。")
    check_units(product, quantity)
    if product.tracking in ("lot", "expiry"):
        ensure(batch, "请填写批号。")
    if product.tracking == "expiry":
        ensure(expiry, "请填写有效期。")
    if product.tracking == "serial":
        ensure(serial, "序列号商品请逐件登记。")
    if serial:
        ensure(quantity == 1, "每个序列号仅登记一件。")
        ensure(
            (product.pk, serial) not in serials
            if serials is not None
            else not StockLot.objects.filter(product=product, serial=serial)
            .exclude(state="empty")
            .exists(),
            "同货主商品的序列号已在库。",
        )
    if expiry:
        ensure(
            isinstance(expiry, date) and (allow_expired or expiry >= today(house, at)),
            "已过期商品须隔离。",
        )
    if made:
        ensure(
            made <= today(house, at) and (not expiry or made <= expiry), "生产时间晚于收货或效期。"
        )


def check_bond(contract, product, bond, quantity, at, transfer=None):
    house = contract.warehouse
    if not bond:
        ensure(
            house.kind != "bonded" and product.category != Category.BONDED, "请指定监管入区批次。"
        )
        return
    ensure(
        house.bond_id == bond.site_id
        and bond.state == "active"
        and not bond.hold
        and bond.product_id == product.pk
        and bond.admitted <= at,
        "请核对所选场所的监管批次、货主商品和入区时间。",
    )
    if bond.parent_id:
        assigned = bond.from_move.stock_orders.exclude(state="void").first()
        ensure(
            not assigned or (transfer and assigned.pk == transfer.pk),
            "此批次已绑定在途库存，请从调拨单接收。",
        )
    linked = fixed_totals(bond.physical, "bond_id", "original", "on_hand").get(
        bond.pk, (ZERO, ZERO)
    )
    ensure(
        linked[0] + quantity <= bond.quantity and linked[1] + quantity <= bond.stock - bond.away,
        "本次收货将超过监管批次可入库数量。",
    )


def target_bin(contract, b, product, quantity, state, plate, *, exclude=None):
    ensure(b.warehouse_id == contract.warehouse_id, "货位不在当前仓库。")
    ensure(state in CONDITIONS, "请核对库存性质。")
    if state == "free":
        ensure(
            b.usage in (*STORAGE, "receive", "check", "returns", "value"),
            "合格品只能进入作业或存储位。",
        )
    if state in ("qa", "hold", "return", "damage"):
        ensure(
            b.usage in ("receive", "check", "returns", "hold", "cross", "value"),
            "请转至收货、待检、退货或隔离位。",
        )
    if plate:
        check_plate(plate)
        from django.db.models import Q

        from .models import HandlingJob, RelayPiece

        ensure(
            not HandlingJob.objects.filter(
                workspace=contract.workspace, plate=plate, active=True
            ).exists(),
            "该标签已分配搬运任务。",
        )
        from .relay import ACTIVE as RELAY_ACTIVE

        ensure(
            not RelayPiece.objects.filter(
                Q(tag=plate) | Q(group=plate), workspace=contract.workspace, state__in=RELAY_ACTIVE
            ).exists(),
            "此标签正在中转仓使用。",
        )
        elsewhere = StockPosition.objects.filter(
            workspace=contract.workspace, plate=plate, quantity__gt=0
        ).exclude(pk=exclude)
        ensure(
            not elsewhere.exclude(bin=b, lot__contract=contract).exists(),
            "该容器标签仍在其他货位或货主下使用。",
        )
    capacity(b, product, quantity, load(b.positions))


def begin(board, contract, kind, at, evidence, source, obj):
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("A stock event needs the workspace transaction")
    chronological(at)
    ensure(
        kind in KINDS and contract.workspace_id == board.ws.pk == obj.workspace_id and evidence,
        "请核对流水来源。",
    )
    if kind not in ("allocate", "unreserve"):
        from .rent_service import touch

        touch(board, contract, at)
    event = board.add(
        StockEvent,
        "WE",
        actor=board.req.member,
        warehouse=contract.warehouse,
        owner=contract.owner,
        kind=kind,
        at=at,
        evidence=evidence,
        source=source,
        related=obj.pk,
        reference=obj.number,
    )
    record_event(board.req, event, "post_stock", kind=kind, reference=obj.number)
    return event


def current(board, pos):
    return StockPosition.objects.select_related(*ACTIVE).get(
        workspace=board.ws, pk=getattr(pos, "pk", pos)
    )


def position(board, event, lot, b, state, plate):
    dest = lot.positions.filter(bin=b, condition=state, plate=plate).first()
    if dest:
        return dest
    return board.add(
        StockPosition, "WP", lot=lot, bin=b, condition=state, plate=plate, last_at=event.at
    )


def check_flow(event, lot):
    ensure(
        event.workspace_id == lot.workspace_id
        and event.warehouse_id == lot.contract.warehouse_id
        and event.owner_id == lot.contract.owner_id == lot.product.owner_id,
        "库存业务须在同一公司、仓库及货主内。",
    )


def post(board, event, pos, amount=ZERO, reservation=ZERO, *, locked=False):
    lot = pos.lot
    check_flow(event, lot)
    if lot.state == "hold" and (amount or reservation > 0):
        ensure(
            event.kind in ("inspect", "hold", "dispose", "receive", "arrive", "return"),
            "批次仍有未解除的库存冻结。",
        )
    ensure(not pos.bin.expected_id, "该货位已锁定待搬入。")
    ensure((not pos.bin.counting and not pos.locked) or locked, "货位库存正在盘点或冻结。")
    ensure(amount or reservation, "出入库及占用变化不可同时为零。")
    if amount:
        chronological(event.at, max(lot.last_at, pos.last_at))
    after = pos.quantity + amount
    reserved = pos.reserved + reservation
    ensure(0 <= reserved <= after < LIMIT, "库存余额不足或存在其他占用。")
    check_units(lot.product, after)
    check_units(lot.product, reserved)
    if lot.serial:
        ensure(after <= 1, "序列号不可重复。")
    revise(
        pos,
        quantity=after,
        reserved=reserved,
        state="active" if after else "empty",
        last_at=event.at if amount else pos.last_at,
    )
    if pos.bin.usage == "pick":
        board.face_bins = getattr(board, "face_bins", set())
        board.face_bins.add(pos.bin_id)
    board.add(
        StockPosting,
        event=event,
        position=pos,
        quantity=amount,
        reservation=reservation,
        after=after,
        committed=reserved,
    )
    return pos


def adjust_lot(lot, event, delta):
    on_hand = lot.on_hand + delta
    ensure(
        0 <= on_hand < LIMIT and (not lot.serial or on_hand <= 1), "请核对批次或序列号的在库数量。"
    )
    if on_hand:
        s = lot.state
        if s == "empty":
            s = "active"
    else:
        s = "empty"
    revise(lot, on_hand=on_hand, state=s, last_at=event.at)


def accept(
    board,
    event,
    contract,
    product,
    b,
    quantity,
    details,
    condition="qa",
    plate="",
    bond=None,
    transfer=None,
):
    applicable(contract, event.at)
    ensure(
        product.state == "active"
        and product.owner_id == contract.owner_id
        and product.workspace_id == contract.workspace_id,
        "商品须属于合同货主并处于在用状态。",
    )
    trace(
        product, quantity, details, event.at, contract.warehouse, allow_expired=condition != "free"
    )
    check_bond(contract, product, bond, quantity, event.at, transfer)
    target_bin(contract, b, product, quantity, condition, plate)
    if contract.weight or contract.volume:
        quota(
            contract, product, quantity, load(StockPosition.objects.filter(lot__contract=contract))
        )
    lot = board.add(
        StockLot,
        "WL",
        contract=contract,
        product=product,
        bond=bond,
        received=event.at,
        last_at=event.at,
        original=quantity,
        **{k: details[k] for k in TRACE if k in details},
    )
    dest = position(board, event, lot, b, condition, plate)
    post(board, event, dest, amount=quantity)
    adjust_lot(lot, event, quantity)
    from .holds import screen

    screen([lot])
    return dest


def relocate(
    board, event, pos, b, quantity, *, condition=None, plate=None, consume=False, locked=False
):
    src = current(board, pos)
    lot = src.lot
    ensure(quantity > 0, "移动数量须为正数。")
    ensure(src.bin.state == "open" or event.kind in ("hold", "dispose", "adjust"), "原位已停用。")
    state = condition or src.condition
    dest_plate = src.plate if plate is None else plate
    ensure(
        (src.bin_id, src.condition, src.plate) != (b.pk, state, dest_plate),
        "请勿在相同位置重复过账。",
    )
    post(board, event, src, -quantity, -quantity if consume else ZERO, locked=locked)
    target_bin(lot.contract, b, lot.product, quantity, state, dest_plate)
    dest = position(board, event, lot, b, state, dest_plate)
    post(board, event, dest, quantity)
    adjust_lot(lot, event, ZERO)
    return dest


def commit(board, event, pos, quantity):
    src = current(board, pos)
    if quantity > 0:
        ensure(usable(src, event.at), "该库存暂时不可用于分配。")
    return post(board, event, src, reservation=quantity)


def withdraw(board, event, pos, quantity, *, consume=False, locked=False):
    src = current(board, pos)
    ensure(quantity > 0, "请核对出库数量。")
    post(board, event, src, -quantity, -quantity if consume else ZERO, locked=locked)
    adjust_lot(src.lot, event, -quantity)
    return src

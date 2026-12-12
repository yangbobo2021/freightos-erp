# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One stock obligation from source reservation to accepted receipt or a verified shortfall."""

from decimal import Decimal

from django.utils import timezone

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..bonded import service as customs
from ..dossiers.common import chronological
from ..supply.catalog import check_units
from . import common as c
from . import incoming, ledger
from .identifiers import scan_stock
from .models import InboundNotice, NoticeLine, StockPosition, StockTransfer, TransferItem

SLUG = "stock-transfers"
MOVING = ("transfer", "temporary")
EXIT = "bond-exit"


def tasks(board, r):
    path = route(SLUG, r.pk)
    resolve_action(board.req, path, "stock-transfer", r.state)
    if r.state in ("reserved", "away"):
        label = "核对出库" if r.state == "reserved" else "核对在途及签收"
        request_action(
            board.req,
            path,
            "stock-transfer",
            r.number + " · " + label,
            due=timezone.localdate(r.due) if r.due else None,
            urgent=bool(r.move_id),
        )


def lines(r):
    return r.items.select_related(
        "intake",
        "position__bin__warehouse",
        "position__lot__contract__owner",
        "position__lot__contract__warehouse",
        "position__lot__product",
        "position__lot__bond",
        "away",
    )


def permitted(contract, target, transit, move, due, items, at, *, reserved=False):
    c.applicable(contract, at)
    kind = move.kind if move else "transfer"
    if kind == "transfer":
        ensure(
            target
            and target.owner_id == contract.owner_id
            and target.warehouse_id != contract.warehouse_id,
            "请选择不同仓库的同货主协议。",
        )
        c.applicable(target, due or at)
        if move:
            ensure(target.warehouse.bond_id == move.target_id, "调入仓库和监管许可不符。")
        else:
            ensure(target.warehouse.kind != "bonded", "普通货物不能直接调入监管仓。")
    else:
        ensure(not target, "该处置不需要第二个仓库。")
    if kind in MOVING:
        ensure(
            transit
            and transit.warehouse_id == contract.warehouse_id
            and transit.state == "open"
            and transit.usage == "transit",
            "请选择原仓的在途位。",
        )
        ensure(due and (reserved or due >= at), "请登记预计到仓或归还时刻。")
        if move:
            ensure(timezone.localdate(due) <= move.due, "预计时间超过允许期限。")
    else:
        ensure(not due and not transit, "直接出区不需要在途位和预计到仓。")
    if move:
        ensure(
            move.state == "approved" and move.lot.site_id == contract.warehouse.bond_id,
            "请匹配已核准且未出区的监管申请。",
        )
        ensure(sum(q for _, q in items) == move.quantity, "实物合计必须等于本次批准数量。")
        customs.check(move, at)
    for position, n in items:
        ensure(
            position.lot.contract_id == contract.pk
            and position.lot.bond_id == (move.lot_id if move else None),
            "库存行与协议或监管批次不符。",
        )
        if kind in ("loss", "destroy"):
            ensure(
                position.condition in ("hold", "damage", "free")
                and not position.locked
                and position.lot.state == "active",
                "处置库存不可用。",
            )
        else:
            ensure(
                c.usable(position, at, supervised=True, allow_reserved=reserved),
                "请核对库存品质、货位及效期。",
            )
        ensure(
            n > 0 and n <= (position.reserved if reserved else position.available),
            "库存可用量不足。",
        )
        if due and position.lot.expiry:
            ensure(
                c.today(contract.warehouse, due) <= position.lot.expiry,
                "预计运输结束时商品已过期。",
            )


def create(board, d):
    items = [(x["position"], x["quantity"]) for x in d.pop("items")]
    ensure(len({x.pk for x, n in items}) == len(items), "同一库存行请合并申请。")
    contract = d["contract"]
    move = d["move"]
    now = timezone.now()
    permitted(contract, d["target"], d["transit"], move, d["due"], items, now)
    r = board.add(
        StockTransfer, "WT", kind=move.kind if move else "transfer", author=board.req.member, **d
    )
    event = ledger.begin(board, contract, "allocate", now, d["evidence"], SLUG, r)
    for pos, n in items:
        board.add(TransferItem, transfer=r, position=pos, quantity=n)
        ledger.post(board, event, pos, reservation=n)
    tasks(board, r)
    return r


def cancel(board, r, d):
    event = ledger.begin(board, r.contract, "unreserve", timezone.now(), d["evidence"], SLUG, r)
    for x in lines(r):
        ledger.post(board, event, x.position, reservation=-x.quantity)
    revise(r, state="void", reason=d["evidence"])
    tasks(board, r)


def dispatch(board, r, d):
    entries = list(lines(r))
    at = d["at"]
    chronological(at)
    checked = {x["item"].pk: x for x in d["scans"]}
    ensure(
        len(checked) == len(d["scans"]) and set(checked) == {x.pk for x in entries},
        "逐行扫描须与全部预留行一致。",
    )
    permitted(
        r.contract,
        r.target,
        r.transit,
        r.move,
        r.due,
        [(x.position, x.quantity) for x in entries],
        at,
        reserved=True,
    )
    for x in entries:
        row = checked[x.pk]
        ensure(
            row["source"] == x.position.bin.code and row["quantity"] == x.quantity,
            "实际货位或数量与清单不一致。",
        )
        scan_stock(x.position, row["scan"])
        x.scan = row["scan"]
    moving = r.kind in MOVING
    if r.move_id:
        customs.dispatch(board, r.move, d, custody=r)
        record_event(board.req, r.move, "warehouse_exit", order=r.number, evidence=d["evidence"])
    event = ledger.begin(
        board, r.contract, "transfer" if moving else EXIT, at, d["evidence"], SLUG, r
    )
    if r.target_id:
        c.applicable(r.target, at)
        r.notice = board.add(
            InboundNotice,
            "ASN",
            contract=r.target,
            author=board.req.member,
            state="expected",
            reference=r.number,
            vendor=r.contract.warehouse.name,
            carrier=r.carrier,
            expected=at,
            until=max(at, r.due),
            evidence=d["evidence"],
        )
        incoming.tasks(board, r.notice)
    for i, x in enumerate(entries, 1):
        if moving:
            position = ledger.relocate(
                board,
                event,
                x.position,
                r.transit,
                x.quantity,
                condition="transit",
                plate=f"{r.number}-{i}",
                consume=True,
            )
            x.away = position
            if r.notice_id:
                x.intake = board.add(
                    NoticeLine,
                    notice=r.notice,
                    line=str(i),
                    product=x.position.lot.product,
                    quantity=x.quantity,
                    batch=x.position.lot.batch,
                )
        else:
            ledger.withdraw(board, event, x.position, x.quantity, consume=True)
            x.received = x.quantity
        revise(x)
    revise(
        r,
        state="away" if moving else "done",
        vehicle=d["vehicle"],
        sent=at,
        finished=None if moving else at,
        dispatched=board.req.member,
    )
    tasks(board, r)


def accepted(r):
    if not r.move_id:
        return None
    ensure(r.move.state == "closed" and r.move.finished_at, "请先在关务核实转入或返还回执。")
    return r.move.intake


def receipt(board, r, d):
    at = d["at"]
    line = d["item"]
    n = d["quantity"]
    chronological(at, r.sent)
    ensure(0 < n <= line.remaining and line.away_id, "本次接收量超过未交接余量。")
    check_units(line.position.lot.product, n)
    scan_stock(line.away, d["scan"])
    target = d["bin"]
    ensure(target.code == d["target"], "请核对到货货位扫码。")
    child = accepted(r)
    if r.move_id:
        ensure(at >= r.move.finished_at, "实物签收早于关务确认时间。")
    result = None
    if r.kind == "temporary":
        ensure(
            n == line.remaining
            and target.warehouse_id == r.contract.warehouse_id
            and target.usage in ("reserve", "pick", "hold"),
            "暂离需按原行整批返还至原场所。",
        )
        p = line.position.lot.product
        flagged = d["damaged"] or bool(d["variance"]) or line.position.lot.state == "hold"
        if p.temperature_min is not None:
            ensure(d["temperature"] is not None, "返还时须记录实测温度。")
            flagged = flagged or not p.temperature_min <= d["temperature"] <= p.temperature_max
        if flagged:
            ensure(d["variance"] and target.usage == "hold", "返还异常须提供差异依据并送隔离位。")
        else:
            ensure(target.usage != "hold", "正常返还请转储备或拣选位。")
        c.applicable(r.contract, at)
        event = ledger.begin(board, r.contract, "return", at, d["evidence"], SLUG, r)
        pos = ledger.relocate(
            board,
            event,
            line.away,
            target,
            n,
            condition="hold" if flagged else "free",
            plate=d["plate"],
        )
        record_event(
            board.req,
            event,
            "bond_return",
            reference=d["reference"],
            scan=d["scan"],
            temperature=str(d["temperature"] or ""),
            variance=d["variance"],
            position=pos.number,
        )
        if flagged:
            from .holds import apply

            apply(
                board,
                pos.lot,
                dict(scope="lot", reference=f"{r.number}.{line.pk}.RETURN", evidence=d["variance"]),
            )
    else:
        ensure(
            target.warehouse_id == r.target.warehouse_id and target.usage in ("receive", "check"),
            "请在目标仓的收货或质检位核对。",
        )
        notice = r.notice
        if notice.state == "expected":
            incoming.arrive(board, notice, dict(at=at, vehicle=r.vehicle, evidence=d["evidence"]))
        ensure(notice.state == "arrived", "调入预报状态不符。")
        old = line.position.lot
        ensure(old.state == "active" and not line.position.locked, "原批次库存已冻结，请先核实。")
        event = ledger.begin(board, r.contract, "arrive", at, d["evidence"], SLUG, r)
        ledger.withdraw(board, event, line.away, n)
        intake = {
            **d,
            **{k: getattr(old, k) for k in ledger.TRACE},
            "line": line.intake,
            "bond": child,
        }
        result = incoming.receive(board, notice, intake, transfer=r)
        from .lineage import connect

        connect(board, SLUG, r, [old], [result[1].lot])
        record_event(board.req, notice, "received_transfer", source=r.number, scan=d["scan"])
    revise(line, received=line.received + n)
    finish(board, r, at)
    return result


def finish(board, r, at):
    done = not any(x.remaining for x in r.items.all())
    revise(r, state="done" if done else "away", finished=at if done else None)
    tasks(board, r)


def shortage(board, r, d):
    item = d["item"]
    ensure(not r.move_id and r.kind == "transfer", "监管在途差异须先办理关务手续。")
    ensure(
        board.req.member.pk not in (r.author_id, r.dispatched_id)
        and not item.intake.receipts.filter(receiver=board.req.member).exists(),
        "请由未参与本次收发的主管核实。",
    )
    ensure(item.remaining > 0, "本行无未达库存。")
    chronological(d["at"], r.sent)
    event = ledger.begin(board, r.contract, "dispose", d["at"], d["evidence"], SLUG, r)
    ledger.withdraw(board, event, item.away, item.remaining)
    revise(
        item, lost=item.lost + item.remaining, shortfall=d["evidence"], approver=board.req.member
    )
    finish(board, r, d["at"])
    if r.state == "done" and not r.notice.items.filter(received__gt=0).exists():
        revise(
            r.notice,
            state="closed",
            close_reason=d["evidence"],
            closer=r.dispatched,
            reviewer=board.req.member,
            decision=d["evidence"],
        )
        incoming.tasks(board, r.notice)


def tally(lot):
    from ..totals import fixed_totals

    q = StockPosition.objects.filter(lot__bond=lot)

    def total(rows):
        return fixed_totals(rows, "lot__bond_id", "quantity").get(lot.pk, (Decimal(0),))[0]

    away = total(q.filter(condition="transit"))
    site = total(q) - away
    return {
        "onsite": site,
        "away": away,
        "gap": lot.stock - lot.away - site,
        "transit_gap": lot.away - away,
    }

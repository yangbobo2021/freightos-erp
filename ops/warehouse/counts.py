# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import amount_text as num
from ..boards.freight import ensure
from ..dossiers.common import chronological
from ..supply.catalog import check_units
from . import common as c
from . import incoming, ledger
from .count_plan import SLUG
from .identifiers import scan_stock
from .models import CountRound, StockPosition


def entries(book):
    return book.entries.select_related(*("position__" + field for field in c.ACTIVE)).order_by(
        "position__bin__code", "id"
    )


def tasks(board, r):
    path = route(SLUG, r.pk)
    resolve_action(board.req, path, "cycle-count", r.state)
    action = {"open": "清点货位", "recount": "安排独立复盘", "review": "盘点结果复核"}.get(r.state)
    if action:
        request_action(
            board.req,
            path,
            "cycle-count",
            r.number + " · " + action,
            owner=r.worker if r.state == "open" else None,
            due=r.due,
            urgent=r.state != "open",
        )


def previous(r):
    return r.rounds.order_by("-seq").first()


def assign(board, r, d):
    last = previous(r)
    ensure(not last or d["worker"] != last.operator, "须换人独立复盘。")
    revise(r, state="open", worker=d["worker"])
    tasks(board, r)


def validate_positions(r):
    expected = list(entries(r))
    ensure(
        expected
        and all(
            row.position.locked
            and row.position.bin.counting
            and row.position.quantity == row.expected
            and not row.position.reserved
            and row.position.lot.contract_id == r.contract_id
            for row in expected
        ),
        "盘点锁定范围已变，请复核。",
    )
    return expected


def tally(board, r, d):
    d["at"] = d["at"] or timezone.now()
    ensure(board.req.member == r.worker, "仅可提交分派给自己的任务。")
    last = previous(r)
    lines = validate_positions(r)
    chronological(
        d["at"],
        max([r.created_at, *[x.position.last_at for x in lines], *([last.at] if last else [])]),
    )
    slots = {x.position.bin.code for x in lines}
    pending = {x.pk: x for x in lines}
    results = []
    differences = False
    for raw in d["items"]:
        row = pending.pop(raw["entry"].pk, None)
        ensure(row, "请勿重复核对同一盘点行。")
        pos = row.position
        n = raw["quantity"]
        ensure(pos.bin.code == raw["bin"], "扫描位置不符。")
        if n:
            ensure(pos.plate == raw["plate"], "实物容器与记录不一致。")
            scan_stock(pos, raw["scan"])
        else:
            ensure(raw["note"], "零库存需说明实物情况。")
        check_units(pos.lot.product, n)
        ensure(not pos.lot.serial or n <= 1, "同一序列号最多一件。")
        results.append(
            dict(
                entry=row.pk,
                quantity=num(n),
                bin=pos.bin.code,
                scan=raw["scan"],
                plate=raw["plate"],
                note=raw["note"],
            )
        )
        differences = differences or n != row.expected
    ensure(not pending, "请逐行核清盘点任务。")
    found = []
    for x in d["found"]:
        ensure(x["bin"] in slots, "发现的实物不在盘点范围。")
        found.append(
            dict(
                bin=x["bin"],
                tag=x["tag"],
                sku=x["sku"],
                batch=x["batch"],
                quantity=num(x["quantity"]),
            )
        )
    ensure(len({x["tag"] for x in found}) == len(found), "账外标签不可重复。")
    found.sort(key=lambda x: x["tag"])
    results.sort(key=lambda x: x["entry"])
    seq = last.seq + 1 if last else 1
    measured = {x["entry"]: x["quantity"] for x in results}
    prior = {x["entry"]: x["quantity"] for x in last.values} if last else {}
    agrees = (measured == prior and last.found == found) if last else not (differences or found)
    board.add(
        CountRound,
        book=r,
        operator=board.req.member,
        seq=seq,
        at=d["at"],
        values=results,
        found=found,
        evidence=d["evidence"],
    )
    revise(r, state="review" if agrees else "recount")
    tasks(board, r)


def unlock(board, r):
    board.face_bins = set()
    for s in r.slots.filter(live=True).select_related("bin"):
        board.face_bins.add(s.bin_id)
        revise(s.bin, counting=False)
        revise(s, live=False)
    for entry in entries(r):
        revise(entry.position, locked=False)


def cancel(board, r, d):
    unlock(board, r)
    revise(
        r, state="void", reviewer=board.req.member, reviewed=timezone.now(), review=d["evidence"]
    )
    tasks(board, r)


def found_notice(board, r, found, at, evidence):
    lines = []
    for i, x in enumerate(found, 1):
        p = r.contract.owner.products.filter(sku=x["sku"], state="active").first()
        ensure(p, "请先核实账外商品并登记货主商品资料。")
        lines.append(
            dict(
                line=str(i),
                product=p,
                quantity=Decimal(x["quantity"]),
                batch=x["batch"],
                allocation=None,
            )
        )
    notice = incoming.create(
        board,
        dict(
            contract=r.contract,
            shipment=None,
            reference=r.number,
            vendor=r.contract.owner.name[:180],
            carrier="Stock count · " + r.number,
            expected=at,
            until=at + timedelta(days=1)
            if not r.contract.end or c.today(r.contract.warehouse, at) < r.contract.end
            else at,
            items=lines,
            evidence=evidence,
        ),
    )
    record_event(board.req, notice, "found_in_count", count=r.number, items=len(found))
    return notice


def approve(board, r, d):
    ensure(
        not r.rounds.filter(operator=board.req.member).exists(), "盘点或复盘人员不能确认最终结果。"
    )
    last = previous(r)
    expected = validate_positions(r)
    if d["decision"] == "recount":
        revise(r, state="recount", review=d["evidence"])
        tasks(board, r)
        return
    at = timezone.now()
    c.applicable(r.contract, at)
    amounts = {x["entry"]: Decimal(x["quantity"]) for x in last.values}
    variances = {x.pk: amounts[x.pk] - x.expected for x in expected}
    changes = {key: value for key, value in variances.items() if value}
    ensure(not changes and not last.found or d["reason"], "存在实物差异，请登记查明原因。")
    ensure(
        all(x.position.lot.state == "active" and x.position.bin.state == "open" for x in expected),
        "货位或批次冻结，须先独立核实。",
    )
    unlock(board, r)
    event = (
        ledger.begin(board, r.contract, "adjust", at, d["evidence"], SLUG, r) if changes else None
    )
    bins = {x.position.bin.code for x in expected if x.pk in changes}
    bins.update(x["bin"] for x in last.found)
    # Decreases first allow an offsetting increase within a full bin.
    for row in sorted(expected, key=lambda x: variances[x.pk]):
        delta = variances[row.pk]
        if delta:
            p = ledger.current(board, row.position_id)
            if delta < 0:
                ledger.withdraw(board, event, p, -delta)
            else:
                ledger.capacity(p.bin, p.lot.product, delta, ledger.load(p.bin.positions))
                ledger.quota(
                    r.contract,
                    p.lot.product,
                    delta,
                    ledger.load(StockPosition.objects.filter(lot__contract=r.contract)),
                )
                ledger.post(board, event, p, delta)
                ledger.adjust_lot(p.lot, event, delta)
        revise(row, actual=amounts[row.pk])
    notice = found_notice(board, r, last.found, at, d["evidence"]) if last.found else None
    scores = {**r.scores, "variances": sorted(bins), "reason": d["reason"]}
    revise(
        r,
        state="done",
        reviewer=board.req.member,
        review=d["evidence"],
        reviewed=at,
        event=event,
        notice=notice,
        scores=scores,
    )
    tasks(board, r)

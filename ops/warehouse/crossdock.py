# SPDX-FileCopyrightText: 2026 yangbobo2021
from copy import copy
from decimal import Decimal

from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import Conflict, record_event, revise
from ..boards.base import command, link, note, option, stamp, suggestions, table
from ..boards.forms import Lookup, code, instant, proof, ref, text
from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, ensure, qty
from ..fulfilment import allocation
from ..fulfilment import service as f
from ..fulfilment.models import AllocationRun, Demand, StockClaim
from . import common as c
from . import incoming, ledger
from .identifiers import scan_stock
from .models import CrossDock, StockPosition
from .slotting import max_units

CROSS = ref(
    "target", "越库位|Cross-dock bin", c.bins("cross", warehouse=lambda r: r.lot.contract.warehouse)
)


def lines(q, req, r):
    return q.filter(
        order__contract=r.lot.contract,
        product=r.lot.product,
        order__state__in=f.RESERVABLE,
        quantity__gt=F("allocated"),
    ).select_related(
        "order__contract__warehouse", "order__contract__owner", "order__sale", "product"
    )


OPEN = Lookup(
    Demand,
    ("line", "product__sku", "order__reference", "order__number"),
    lambda x: f"{x.order.number} · {x.line} · {num(x.quantity - x.allocated)}",
    lines,
)


def candidates(board, r, target):
    src = r.position
    now = timezone.now()
    cn = r.lot.contract
    p = r.lot.product
    ensure(
        src
        and c.usable(src, pick=False)
        and not r.lot.bond_id
        and src.available == r.accepted - r.stowed,
        "只可越库已通过质检、未受限制的待上架货物。",
    )
    current = ledger.load(target.positions)
    ledger.capacity(target, p, Decimal(1 if p.tracking == "serial" else "0.001"), current)
    free = min(src.available, max_units(target, current, p))
    other = list(
        StockPosition.objects.filter(
            lot__contract=cn, lot__product=p, state="active", bin__usage__in=c.PICKABLE
        ).select_related(*c.ACTIVE)
    )
    proxy = copy(src)
    proxy.bin = target
    q = OPEN.query(board.req, r).order_by("order__priority", "order__due", "pk")
    result = []
    for row in q:
        try:
            f.check_order(row.order)
        except ValidationError:
            continue
        day = c.today(cn.warehouse, max(row.order.due, now))
        if allocation.exclude(proxy, row, day, now):
            continue
        if row.single:
            prior = row.claims.exclude(state="released").select_related("position__lot").first()
            if prior and allocation.lot_group(prior.position) != allocation.lot_group(proxy):
                continue
        # Keep contract rotation even when a direct transfer would be shorter.
        earlier = any(
            allocation.sort_key(pos, cn.policy) < allocation.sort_key(proxy, cn.policy)
            and not allocation.exclude(pos, row, day, now)
            and (not row.cases or pos.available >= p.multiple)
            and (
                not row.single
                or not row.allocated
                or allocation.lot_group(pos) == allocation.lot_group(proxy)
            )
            for pos in other
        )
        if earlier:
            continue
        n = min(free, row.quantity - row.allocated)
        if row.cases:
            n = n // p.multiple * p.multiple
        if n:
            token = canonical_digest(
                r.pk,
                r.version,
                r.lot.version,
                src.version,
                p.version,
                cn.version,
                target.pk,
                target.version,
                row.pk,
                row.version,
                row.order.version,
                n,
            )
            result.append((row, n, token))
    return result


def history(r):
    data = r.crossings.select_related("demand__order", "event", "position__bin")
    if data:
        return table(
            "越库去向|Cross-dock transfers",
            [
                "出货指令|Outbound",
                "行|Line",
                "越库位|Bin",
                "数量|Quantity",
                "扫描|Scanned",
                "实绩|Time",
                "流水|Posting",
            ],
            [
                [
                    link(x.demand.order, f.OUT),
                    x.demand.line,
                    c.at_bin(x.position.bin),
                    num(x.quantity),
                    x.scan,
                    stamp(x.event.at),
                    link(x.event, c.EVENTS),
                ]
                for x in data
            ],
        )


def cross(board, r, d):
    row = d["demand"]
    b = d["target"]
    n = d["quantity"]
    choices = candidates(board, r, b)
    expected = next(((q, t) for x, q, t in choices if x == row), None)
    if not expected or expected[1] != d["snapshot"]:
        raise Conflict("到货或出货指令已变化，请重新匹配。")
    ensure(
        n <= expected[0] and (not row.cases or n % row.product.multiple == 0),
        "越库数量超过缺口、库容或包装限制。",
    )
    src = r.position
    ensure(
        d["source"] == src.bin.code and d["bin"] == b.code and src.plate == d["from_plate"],
        "来源、托盘或越库位实扫不符。",
    )
    scan_stock(src, d["scan"])
    event = ledger.begin(
        board, r.lot.contract, "cross", d["at"], d["evidence"], incoming.RECEIPTS, r
    )
    pos = ledger.relocate(board, event, src, b, n, plate=d["plate"])
    ledger.commit(board, event, pos, n)
    cn = r.lot.contract
    facts = dict(
        site=cn.warehouse.code,
        contract=cn.pk,
        policy=cn.policy,
        receipt=r.number,
        picks=[dict(position=pos.pk, line=row.line, quantity=num(n), bin=b.code)],
        items=[
            dict(
                line=row.line,
                sku=row.product.sku,
                quantity=num(row.quantity - row.allocated),
                allocated=num(n),
                missing=num(row.quantity - row.allocated - n),
                why=[] if row.quantity == row.allocated + n else ["low"],
            )
        ],
    )
    run = board.add(
        AllocationRun,
        order=row.order,
        event=event,
        actor=board.req.member,
        details=facts,
        snapshot=d["snapshot"],
        evidence=d["evidence"],
    )
    claim = board.add(StockClaim, demand=row, position=pos, quantity=n, plan=run)
    board.add(
        CrossDock,
        receipt=r,
        demand=row,
        event=event,
        position=pos,
        claim=claim,
        quantity=n,
        scan=d["scan"],
    )
    revise(row, allocated=row.allocated + n)
    f.set_status(board, row.order)
    record_event(board.req, row.order, "cross_dock", receipt=r.number, line=row.line, quantity=n)
    total = r.stowed + n
    revise(r, stowed=total, state="done" if r.accepted == total else "stow")
    revise(r.line.notice)
    incoming.tasks(board, r.line.notice, r)


def allowed(r):
    return r.state == "stow" and not r.lot.bond_id


class CrossActions(c.StockBoard):
    @command(
        "match",
        "匹配越库需求|Match outbound orders",
        [CROSS],
        preview=True,
        when=allowed,
        style="ai",
    )
    def preview_transfer(self, r, d):
        results = candidates(self, r, d["target"])
        return suggestions(
            "cross",
            [
                option(
                    x.order.number,
                    f"{x.product.sku} · {num(n)} {x.product.uom} → {d['target'].code}",
                    dict(demand=x.pk, target=d["target"].pk, snapshot=token, quantity=num(n)),
                    [
                        table(
                            "出货缺口|Short demand",
                            [
                                "指令|Order",
                                "行|Line",
                                "交期|Due",
                                "优先|Priority",
                                "未配|Unfilled",
                                "建议|Proposed",
                            ],
                            [
                                [
                                    link(x.order, f.OUT),
                                    x.line,
                                    stamp(x.order.due),
                                    x.order.priority,
                                    num(x.quantity - x.allocated),
                                    num(n),
                                ]
                            ],
                        )
                    ],
                )
                for x, n, token in results[:40]
            ],
            "同仓同货主，优先处理高优先级和早交期。核对现有可用批次的合同出库顺序。|Same site and owner. Priority and due date first, subject to stock rotation.",
            []
            if results
            else [
                note(
                    "未匹配到满足货物限制、库存顺序及库容的待配行。|No compatible order lines under current rotation and space constraints.",
                    "warning",
                )
            ],
        )

    @command(
        "cross",
        "确认越库|Confirm transfer",
        [
            CROSS,
            ref("demand", "出货需求|Outbound line", OPEN),
            qty(),
            text("snapshot", "版本|Snapshot", 64, readonly=True),
            code("source", "来源位实扫|Source scan", 60, scanner=True),
            text("from_plate", "原托盘|Original plate", 80, False),
            text("scan", "货物实扫|Item scan", 250, scanner=True),
            code("bin", "越库位实扫|Destination scan", 60, scanner=True),
            c.PLATE,
            instant("at", "越库时间|Transfer time"),
            proof(),
        ],
        when=allowed,
    )
    def confirm(self, r, d):
        cross(self, r, d)

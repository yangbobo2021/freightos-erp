# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Feasible stock by contract. Consume one virtual pool per site across all lines."""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.utils import timezone

from ..access import Conflict, revise
from ..boards.base import option, suggestions, table
from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, ensure
from ..warehouse import common as c
from ..warehouse import ledger
from ..warehouse.models import StockPosition, StorageContract
from . import service as f
from .models import AllocationRun, StockClaim

WHY = {
    "none": "无在库量|No on-hand stock",
    "blocked": "占用、冻结、监管或非可拣位|Committed, held, supervised or not pickable",
    "batch": "批号或序号不符|Lot or serial mismatch",
    "zone": "不在指定区|Outside requested zone",
    "expiry": "交期余效不足|Insufficient shelf life on delivery",
    "case": "不够整包装|No whole pack",
    "single": "限同批|One lot required",
    "low": "可用量不足|Insufficient availability",
}


def sort_key(pos, policy):
    lot = pos.lot
    fifo = lot.received.timestamp()
    return (
        lot.expiry or date.max if policy == "fefo" else date.max,
        -fifo if policy == "lifo" else fifo,
        {"cross": 0, "pick": 1}.get(pos.bin.usage, 2),
        pos.bin.priority,
        pos.pk,
    )


def lot_group(pos):
    return pos.lot.batch or ("internal", pos.lot_id)


def exclude(p, line, due, now):
    if not c.usable(p, now):
        return "blocked"
    if line.zone and line.zone != p.bin.zone:
        return "zone"
    lot = p.lot
    if (line.serial and lot.serial != line.serial) or (line.batch and lot.batch != line.batch):
        return "batch"
    if not expiry(lot, line, due):
        return "expiry"
    return ""


def expiry(lot, line, due):
    if not lot.expiry:
        return not line.min_days
    return (lot.expiry - due).days >= max(lot.contract.min_days, line.min_days)


def allocate(r, cn, rows, now):
    q = StockPosition.objects.filter(
        workspace=r.workspace,
        lot__contract=cn,
        state="active",
        lot__product_id__in={x.product_id for x in rows},
    ).select_related(*c.ACTIVE)
    stock = defaultdict(list)
    pool = {}
    for pos in sorted(q, key=lambda p: sort_key(p, cn.policy)):
        stock[pos.lot.product_id].append(pos)
        pool[pos.pk] = pos.available
    due = c.today(cn.warehouse, max(r.due, now))
    selected = {
        x.demand_id: lot_group(x.position)
        for x in f.claims(r).filter(state__in=["reserved", "picked"])
        if x.demand.single
    }
    picks = []
    report = []
    priorities = []
    for line in rows:
        if line.quantity == line.allocated:
            continue
        choices = []
        reasons = set()
        for p in stock[line.product_id]:
            reason = exclude(p, line, due, now)
            if reason:
                reasons.add(reason)
            elif line.pk in selected and selected[line.pk] != lot_group(p):
                reasons.add("single")
            else:
                choices.append(p)
        priorities.append(
            (
                len(choices),
                not line.single,
                not line.cases,
                -line.min_days,
                line.pk,
                line,
                choices,
                reasons,
            )
        )
    for *_, line, choices, reasons in sorted(priorities):
        need = line.quantity - line.allocated
        remaining = need
        usable = []
        groups = defaultdict(Decimal)
        for p in choices:
            n = pool[p.pk]
            if line.cases:
                n = n // line.product.multiple * line.product.multiple
                if n < pool[p.pk]:
                    reasons.add("case")
            if n:
                usable.append((p, n))
                groups[lot_group(p)] += n
        if line.single and len(groups) > 1:
            best = max(groups, key=lambda key: min(groups[key], need))
            usable = [(p, n) for p, n in usable if lot_group(p) == best]
            reasons.add("single")
        for p, n in usable:
            q = min(remaining, n)
            pool[p.pk] -= q
            remaining -= q
            picks.append(
                dict(
                    demand=line.pk,
                    line=line.line,
                    sku=line.product.sku,
                    position=p.pk,
                    position_version=p.version,
                    product_version=p.lot.product.version,
                    bin_version=p.bin.version,
                    lot_version=p.lot.version,
                    bin=p.bin.code,
                    lot=p.lot.number,
                    batch=p.lot.batch,
                    serial=p.lot.serial,
                    expiry=str(p.lot.expiry or ""),
                    plate=p.plate,
                    quantity=num(q),
                )
            )
            if not remaining:
                break
        why = sorted(reasons) if remaining else []
        if remaining and not why:
            why = ["low" if stock[line.product_id] else "none"]
        report.append(
            dict(
                line=line.line,
                sku=line.product.sku,
                quantity=num(need),
                allocated=num(need - remaining),
                missing=num(remaining),
                why=why,
            )
        )
    facts = dict(
        order=r.pk,
        version=r.version,
        contract=cn.pk,
        terms=cn.version,
        site=cn.warehouse.code,
        policy=cn.policy,
        picks=picks,
        items=report,
    )
    return facts, canonical_digest(facts)


def eligible(r):
    q = StorageContract.objects.filter(
        workspace=r.workspace, owner=r.contract.owner, state="active"
    ).select_related("owner", "warehouse")
    if r.state != "open" or r.shipment_id:
        q = q.filter(pk=r.contract_id)
    return [
        cn
        for cn in q.order_by("pk")
        if c.in_scope(cn)
        and c.in_scope(cn, r.due)
        and not cn.releases.filter(channel=r.channel, reference=r.reference)
        .exclude(state="void")
        .exclude(pk=r.pk)
        .exists()
    ]


def why(x):
    return [" / ".join(WHY[k].split("|")[i] for k in x["why"]) for i in (0, 1)]


def report(info):
    return table(
        "逐行承诺|By line",
        ["行|Line", "SKU", "待配|Open", "本次|Assigned", "缺口|Short", "约束|Constraints"],
        [
            [x["line"], x["sku"], x["quantity"], x["allocated"], x["missing"], why(x)]
            for x in info["items"]
        ],
    )


def compare(r):
    f.check_order(r)
    rows = list(f.demands(r))
    now = timezone.now()
    choices = []
    for cn in eligible(r):
        facts, token = allocate(r, cn, rows, now)
        sites = cn.warehouse.code
        done = sum(1 for x in facts["items"] if x["missing"] == "0")
        fill = sum(Decimal(x["allocated"]) / Decimal(x["quantity"]) for x in facts["items"])
        count = len(facts["items"])
        title = f"{sites} · {cn.warehouse.place}"
        tag = "按原仓|Keep site" if cn.pk == r.contract_id else "改派仓库|Switch site"
        picks = table(
            "库存来源|Proposed stock",
            [
                "行|Line",
                "库位|Bin",
                "托盘|Plate",
                "批次|Lot",
                "批号|Batch",
                "序号|Serial",
                "有效至|Expiry",
                "数量|Quantity",
            ],
            [
                [
                    v[k]
                    for k in (
                        "line",
                        "bin",
                        "plate",
                        "lot",
                        "batch",
                        "serial",
                        "expiry",
                        "quantity",
                    )
                ]
                for v in facts["picks"]
            ],
        )
        item = option(
            title,
            f"{done}/{count} 行可配齐 · {cn.policy.upper()}|{done}/{count} lines in full · {cn.policy.upper()}",
            dict(contract=cn.pk, snapshot=token),
            [report(facts), picks],
            tag,
        )
        choices.append((done, fill, cn.pk == r.contract_id, -len(facts["picks"]), -cn.pk, item))
    return suggestions(
        "reserve",
        [v[-1] for v in sorted(choices, reverse=True)],
        "优先满足候选最少的行，按齐套行数、平均满足率、原仓和拣选次数排序。零分配时只登记缺口。|Constrained lines first. Sites ranked by complete lines, mean fill, original site and picks. Zero allocations record shortages only.",
    )


def reserve(board, r, d):
    f.check_order(r)
    cn = d["contract"]
    ensure(cn in eligible(r), "此仓无法承接当前任务。")
    items = {x.pk: x for x in f.demands(r)}
    now = timezone.now()
    facts, token = allocate(r, cn, list(items.values()), now)
    if d["snapshot"] != token:
        raise Conflict("库存、出库限制或分配方案已变动，请重新比选。")
    if r.contract_id != cn.pk:
        ensure(facts["picks"], "暂时无库存，请保留原仓。")
        revise(r, contract=cn)
    event = (
        ledger.begin(board, cn, "allocate", now, d["evidence"], f.OUT, r)
        if facts["picks"]
        else None
    )
    run = board.add(
        AllocationRun,
        order=r,
        actor=board.req.member,
        details=facts,
        event=event,
        snapshot=token,
        evidence=d["evidence"],
    )
    for v in facts["picks"]:
        item = items[v["demand"]]
        n = Decimal(v["quantity"])
        pos = ledger.commit(board, event, v["position"], n)
        board.add(StockClaim, demand=item, plan=run, position=pos, quantity=n)
        revise(item, allocated=item.allocated + n)
    f.set_status(board, r)

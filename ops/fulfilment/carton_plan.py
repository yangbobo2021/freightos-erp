# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Revalidate measured packing inputs before turning a preview into carton jobs."""

from collections import Counter
from decimal import Decimal

from django.utils import timezone

from ..access import Conflict, record_event, revise
from ..boards.base import note, option, suggestions, table
from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, ensure
from ..warehouse import common as c
from . import allocation, picking
from . import carton_fit as fitting
from . import service as f
from .models import BoxType, Carton, CartonLine, PackPlan, PackRule

CARTONS = "cartons"
BOXES = "box-types"
RULES = "pack-rules"
STATES = {
    "open": "待装箱|Open",
    "filling": "装箱中|Filling",
    "sealed": "已封箱|Sealed",
    "staged": "已集货|Staged",
    "loaded": "已装车|Loaded",
    "sent": "已出库|Sent",
    "void": "已撤销|Void",
}
ISSUES = {
    "unit": "实拣行数量与包装单元不整除|Incomplete packing unit in a pick",
    "size": "尺寸、重量或体积不匹配|Dimensions, weight or volume do not fit",
    "rule": "未配置商品装箱规则|Missing product pack rule",
    "box": "未配置可用包装规格|No active packaging",
    "limit": "超过单次 500 箱，请拆分出货计划|Split into orders of at most 500 cartons",
}


def dimensions(size):
    return " × ".join(str(n) for n in size)


def safe(r, pos, line, at=None):
    lot = pos.lot
    at = at or timezone.now()
    ensure(
        lot.contract_id == r.contract_id
        and lot.product_id == line.product_id
        and line.order_id == r.pk,
        "货主、批次或出货行不符。",
    )
    ensure(
        pos.state == "active"
        and not pos.locked
        and pos.bin.state == "open"
        and lot.state == "active"
        and lot.product.state == "active"
        and not lot.bond_id,
        "货物已移动、冻结或不在可交运状态。",
    )
    day = c.today(r.contract.warehouse, max(r.due, at, timezone.now()))
    ensure(allocation.expiry(lot, line, day), "交付时的剩余效期不足。")


def inputs(r, d):
    f.check_order(r)
    scans = list(picking.scans(r))
    ensure(scans and not any(x.packed for x in scans), "请核对拣选与装箱实绩。")
    boxes = BoxType.objects.filter(contract=r.contract, state="active").order_by("pk")
    if d["box"]:
        boxes = boxes.filter(pk=d["box"].pk)
    if not boxes:
        return [], [], [], [(r.number, "box")]
    rules = {
        v.product_id: v
        for v in PackRule.objects.filter(
            workspace=r.workspace,
            state="active",
            product_id__in={s.position.lot.product_id for s in scans},
        ).select_related("product")
    }
    items = []
    issues = []
    evidence = []
    amounts = Counter()
    balances = Counter()
    for scan in scans:
        pos = scan.position
        line = scan.step.claim.demand
        safe(r, pos, line)
        ensure(pos.condition == "picked", "请先核对周转箱。")
        amounts[line.pk] += scan.quantity
        balances[pos.pk] += scan.quantity
        ensure(balances[pos.pk] <= pos.quantity, "周转箱库存与拣选记录不符。")
        rule = rules.get(line.product_id)
        if not rule:
            issues.append((line.product.sku, "rule"))
            continue
        evidence.append(
            [
                scan.pk,
                scan.version,
                rule.pk,
                rule.version,
                rule.product.version,
                pos.pk,
                pos.version,
                pos.lot.version,
                pos.bin.version,
            ]
        )
        items.append(fitting.Item(scan.pk, rule, scan.quantity, pos.lot.number))
    ensure(all(x.quantity == amounts[x.pk] for x in f.demands(r)), "逐行拣货数量未齐。")
    return items, list(boxes), evidence, issues


def suggest(r, source, strategy):
    items, boxes, versions, issues = source
    if issues:
        return {}, None, issues
    carts, issues = fitting.fit(items, boxes, strategy)
    if issues:
        return {}, None, issues
    data = dict(
        order=r.pk,
        version=r.version,
        strategy=strategy,
        boxes=[b.serialize() for b in carts],
        gross=num(sum(b.weight for b in carts)),
        cube=num(sum(Decimal(b.serialize()["volume"]) for b in carts)),
    )
    return data, canonical_digest(data, versions, [(b.pk, b.version) for b in boxes]), []


def preview(r, d):
    source = inputs(r, d)
    seen = set()
    options = []
    warnings = []
    for strategy, title in fitting.STRATEGIES.items():
        data, token, issues = suggest(r, source, strategy)
        if issues:
            warnings.extend(issues)
            continue
        h = canonical_digest(data["boxes"])
        if h in seen:
            continue
        seen.add(h)
        boxes = data["boxes"]
        pieces = table(
            "按箱装载|Carton contents",
            [
                "序|Box",
                "规格|Type",
                "内径 mm|Inner mm",
                "商品与数量|SKU and quantity",
                "毛重 kg|Gross kg",
                "限重 kg|Limit kg",
            ],
            [
                [
                    k,
                    b["code"],
                    dimensions(b["inner"]),
                    ", ".join(f"{x['sku']} × {x['quantity']}" for x in b["items"]),
                    b["gross"],
                    b["limit"],
                ]
                for k, b in enumerate(boxes, 1)
            ],
        )
        summary = f"{len(boxes)} · {data['gross']} kg · {data['cube']} m³"
        options.append(
            option(
                title,
                summary,
                dict(strategy=strategy, box=d["box"].pk if d["box"] else None, snapshot=token),
                [pieces],
                ["方案", "Plan"],
            )
        )
    return suggestions(
        "approve-pack",
        options,
        "根据装箱单元和可转方向分割可用空间。每层须由下层支撑，按较大体积核对商品与量测数据。相同方案已合并，需现场复核。|Conservative grid packing requires full support. Uses the greater of measured and recorded volume. Identical plans are merged. Verify actual fit.",
        [
            note([f"{sku} · {t}" for t in ISSUES[reason].split("|")], "warning")
            for sku, reason in dict.fromkeys(warnings)
        ]
        if not options
        else [],
    )


def accept(board, r, d):
    data, token, issues = suggest(r, inputs(r, d), d["strategy"])
    if issues or token != d["snapshot"]:
        raise Conflict("分箱依据已改变，请重新核对。")
    plan = board.add(
        PackPlan,
        order=r,
        actor=board.req.member,
        facts=data,
        snapshot=token,
        strategy=d["strategy"],
        evidence=d["evidence"],
    )
    for seq, meta in enumerate(data["boxes"], 1):
        carton = board.add(
            Carton,
            "CTN",
            order=r,
            plan=plan,
            seq=seq,
            box_id=meta["box"],
            weight=Decimal(meta["gross"]),
        )
        CartonLine.objects.bulk_create(
            [
                CartonLine(
                    workspace=board.ws,
                    carton=carton,
                    scan_id=x["scan"],
                    rule_id=x["rule"],
                    quantity=Decimal(x["quantity"]),
                    placement=x["blocks"],
                )
                for x in meta["items"]
            ]
        )
        record_event(board.req, carton, "create_pack", source=r.number, seq=seq)
    revise(r, state="packing")
    f.tasks(board.req, r)


def discard(board, r, d):
    current = r.packing_plans.get(state="active")
    ensure(
        not current.cartons.exclude(state="open").exists()
        and not r.scans.filter(packed__gt=0).exists(),
        "请先核对或撤销包装实绩。",
    )
    for carton in current.cartons.all():
        revise(carton, state="void")
        record_event(board.req, carton, "cancel_plan", source=r.number, reason=d["evidence"])
    revise(current, state="void", reason=d["evidence"])
    revise(r, state="picked")
    f.tasks(board.req, r)

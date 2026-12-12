# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Construct feasible picking waves, then optimize an open aisle tour back to packing."""

from collections import Counter, defaultdict
from decimal import Decimal

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import Conflict
from ..boards.base import note, option, suggestions, table
from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, ensure
from ..warehouse import common as c
from ..warehouse import ledger
from ..warehouse.slotting import distance
from . import allocation
from . import service as f
from .models import PickTask, StockClaim

WAVES = "pick-waves"
STRATEGIES = {
    "priority": "交期优先|Priority and deadline",
    "near": "就近集拣|Clustered route",
    "reliable": "减少短拣|Reduce short picks",
}
ACTIVE = ("open", "issue")


def length(bins, base):
    return sum(distance(a, b) for a, b in zip([base, *bins], [*bins, base]))


def tour(claims, base):
    grouped = defaultdict(list)
    for claim in claims:
        grouped[claim.position.bin].append(claim)
    start = list(grouped)
    route = [base]
    remaining = set(start)
    while remaining:
        here = route[-1]
        b = min(remaining, key=lambda b: (distance(here, b), b.code, b.pk))
        route.append(b)
        remaining.remove(b)
    route.append(base)
    # Two-edge exchanges never worsen the constructed route.
    for _ in range(8):
        improved = False
        for i in range(1, len(route) - 2):
            for j in range(i + 1, len(route) - 1):
                a, b, x, y = route[i - 1], route[i], route[j], route[j + 1]
                if distance(a, x) + distance(b, y) < distance(a, b) + distance(x, y):
                    route[i : j + 1] = reversed(route[i : j + 1])
                    improved = True
        if not improved:
            break
    proposed = route[1:-1]
    if length(start, base) < length(proposed, base):
        proposed = start
    return [x for b in proposed for x in grouped[b]], length(start, base), length(proposed, base)


def history(cn):
    counts = Counter()
    failures = Counter()
    for b, status, issue in (
        PickTask.objects.filter(wave__contract=cn, state__in=("done", "short"))
        .order_by("-id")
        .values_list("claim__position__bin_id", "state", "issue")[:2000]
    ):
        counts[b] += 1
        if status == "short" or issue:
            failures[b] += 1
    return counts, failures


def pipeline(pack):
    load = ledger.load(pack.positions)
    pending = PickTask.objects.filter(wave__pack=pack, state__in=ACTIVE).select_related(
        "claim__demand__product"
    )
    for task in pending:
        load.add(task.claim.demand.product, task.quantity - task.picked)
    return load


def candidates(d):
    cn = d["contract"]
    c.applicable(cn)
    ensure(d["pack"].warehouse_id == cn.warehouse_id, "包装位与仓库不符。")
    qs = StockClaim.objects.filter(
        workspace=cn.workspace,
        demand__order__contract=cn,
        demand__order__state__in=("reserved", "waved"),
        state="reserved",
    ).exclude(steps__state__in=ACTIVE)
    if d["zone"]:
        qs = qs.filter(position__bin__zone=d["zone"])
    if d["cutoff"]:
        qs = qs.filter(demand__order__due__lte=d["cutoff"])
    if d["order"]:
        qs = qs.filter(demand__order=d["order"])
    return qs.select_related(
        "demand__order__contract__owner",
        "demand__order__contract__warehouse",
        "demand__order__sale",
        "demand__product",
        *("position__" + s for s in c.ACTIVE),
    ).order_by("demand__order__priority", "demand__order__due", "pk")


def stock_ok(claim, at, used=0):
    p = claim.position
    line = claim.demand
    day = c.today(p.bin.warehouse, max(at, line.order.due))
    return (
        c.usable(p, at, allow_reserved=True)
        and p.reserved >= claim.quantity - used
        and allocation.expiry(p.lot, line, day)
    )


def manifest(d, strategy):
    now = timezone.now()
    base = d["pack"]
    load = pipeline(base)
    visits, issues = history(d["contract"])
    skip = Counter()
    opts = []
    checked = {}
    for claim in candidates(d).iterator(chunk_size=500):
        order = claim.demand.order
        if order.pk not in checked:
            try:
                f.check_order(order)
                checked[order.pk] = True
            except ValidationError:
                checked[order.pk] = False
        if not checked[order.pk]:
            skip["order"] += 1
            continue
        if not stock_ok(claim, now):
            skip["stock"] += 1
            continue
        b = claim.position.bin
        posterior = (issues[b.pk] + 1) / (visits[b.pk] + 10)
        pref = (
            order.due
            if strategy == "priority"
            else distance(base, b)
            if strategy == "near"
            else posterior
        )
        opts.append((order.priority, pref, order.due, order.pk, claim.pk, claim))
    used = set()
    weight = volume = Decimal(0)
    taken = {}
    chosen = []
    for *_, claim in sorted(opts):
        line = claim.demand
        order = line.order
        product = line.product
        if len(chosen) >= d["max_picks"] or (len(used) >= d["max_orders"] and order.pk not in used):
            skip["count"] += 1
            continue
        step = (
            product.multiple
            if line.cases
            else Decimal(1 if product.tracking == "serial" else "0.001")
        )
        n = min(
            claim.quantity,
            (d["weight"] - weight) / product.weight,
            (d["volume"] - volume) / product.volume,
            (base.weight - load.weight) / product.weight,
            (base.volume - load.volume) / product.volume,
        )
        n = (n // step) * step
        if n <= 0:
            skip["capacity"] += 1
            continue
        try:
            ledger.capacity(base, product, n, load)
        except ValidationError:
            skip["bin"] += 1
            continue
        load.add(product, n)
        chosen.append(claim)
        used.add(order.pk)
        weight += n * product.weight
        volume += n * product.volume
        taken[claim.pk] = n
    route, before, after = tour(chosen, base)
    rows = []
    for claim in route:
        line = claim.demand
        pos = claim.position
        b = pos.bin
        rows.append(
            dict(
                claim=claim.pk,
                order=line.order.number,
                line=line.line,
                due=line.order.due.isoformat(),
                sku=line.product.sku,
                bin=b.code,
                lot=pos.lot.number,
                plate=pos.plate,
                quantity=num(taken[claim.pk]),
                visits=visits[b.pk],
                problems=issues[b.pk],
                versions=[
                    claim.version,
                    pos.version,
                    pos.lot.version,
                    line.order.version,
                    b.version,
                ],
            )
        )
    info = dict(
        contract=d["contract"].pk,
        terms=d["contract"].version,
        pack=base.pk,
        bin=base.code,
        version=base.version,
        strategy=strategy,
        orders=len(used),
        weight=num(weight),
        volume=num(volume),
        steps=rows,
        before=before,
        distance=after,
        skip=dict(skip),
    )
    params = values(d)
    return info, canonical_digest(info, params)


def values(d):
    return dict(
        contract=d["contract"].pk,
        zone=d["zone"],
        order=d["order"].pk if d["order"] else None,
        cutoff=d["cutoff"].isoformat() if d["cutoff"] else None,
        pack=d["pack"].pk,
        weight=num(d["weight"]),
        volume=num(d["volume"]),
        max_orders=d["max_orders"],
        max_picks=d["max_picks"],
    )


EXCLUSIONS = {
    "order": "订单待核对|Order needs review",
    "stock": "库存不可用|Blocked stock",
    "count": "单量或拣选次数|Orders or picks",
    "capacity": "重量体积或整包|Load or pack size",
    "bin": "包装位限制|Packing bin restrictions",
}


def omitted(info):
    return [
        " · ".join(f"{EXCLUSIONS[k].split('|')[i]} {n}" for k, n in info["skip"].items())
        for i in (0, 1)
    ]


def compare(d):
    options = []
    seen = set()
    for key, title in STRATEGIES.items():
        plan, snapshot = manifest(d, key)
        ids = tuple((s["claim"], s["quantity"]) for s in plan["steps"])
        if not ids or ids in seen:
            continue
        seen.add(ids)
        summary = [
            f"{plan['orders']} 单 · {plan['weight']} kg · {plan['volume']} m³",
            f"{plan['orders']} orders · {plan['weight']} kg · {plan['volume']} m³",
        ]
        stops = table(
            "推荐路径|Proposed route",
            [
                "位置|Bin",
                "单号|Order",
                "行|Line",
                "SKU",
                "件量|Units",
                "批次|Lot",
                "历史异常 / 次数|Issues / picks",
            ],
            [
                [
                    s["bin"],
                    s["order"],
                    s["line"],
                    s["sku"],
                    s["quantity"],
                    s["lot"],
                    f"{s['problems']} / {s['visits']}",
                ]
                for s in plan["steps"]
            ],
        )
        extra = table(
            "未入选|Excluded",
            ["约束|Constraint", "任务数|Picks"],
            [[EXCLUSIONS[k].split("|"), n] for k, n in plan["skip"].items()],
        )
        desc = f"{plan['bin']} · {plan['before']} → {plan['distance']}"
        options.append(
            option(
                title,
                summary,
                dict(**values(d), strategy=key, snapshot=snapshot),
                [stops, extra],
                desc,
            )
        )
    return suggestions(
        "new",
        options,
        "相同优先级内比较交期、接近包装位及同仓库位近 2,000 次任务的平滑异常率。路径为从包装位出发并返回的相对距离，不含通道临时封闭。|Tie-break by due date, proximity or smoothed bin issues over the last 2,000 completed tasks. Route scores measure relative return distance, excluding temporary barriers.",
        []
        if options
        else [
            note(
                [
                    "无可执行任务。" + " ".join(omitted(plan)[:1]),
                    "No feasible picks. " + omitted(plan)[1],
                ],
                "warning",
            )
        ],
    )


def checked(d):
    plan, token = manifest(d, d["strategy"])
    if token != d["snapshot"]:
        raise Conflict("拣选条件或预留已变，请重新规划。")
    ensure(plan["steps"], "请先生成可执行的计划。")
    return plan

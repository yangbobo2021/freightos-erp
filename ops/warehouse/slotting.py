# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Feasibility first, then a learned bin preference, proximity and space utilization."""

from collections import Counter
from datetime import timedelta
from decimal import ROUND_FLOOR, Decimal

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import Conflict, revise
from ..boards.base import group, option, suggestions, table
from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, ensure
from . import common as c
from . import ledger
from .incoming import RECEIPTS, tasks
from .models import PutawayRecord, StockPosition, StockPosting

METHODS = {
    "balanced": "平衡方案|Balanced",
    "distance": "减少搬运|Shorter movement",
    "density": "并位优先|Consolidate",
}
MANUAL = {**METHODS, "manual": "人工指定|Manual"}
DEST = ("pick", "reserve")


def max_units(b, load, p):
    step = Decimal(1) if p.tracking == "serial" else Decimal("0.001")
    raw = min((b.volume - load.volume) / p.volume, (b.weight - load.weight) / p.weight)
    return max(Decimal(0), raw.quantize(step, rounding=ROUND_FLOOR))


def distance(a, b):
    return (
        abs(a.aisle - b.aisle)
        + abs(a.bay - b.bay)
        + 2 * abs(a.level - b.level)
        + (5 if a.zone != b.zone else 0)
    )


def experience(contract, p):
    counts = Counter()
    history = (
        PutawayRecord.objects.filter(receipt__lot__contract=contract, receipt__lot__product=p)
        .order_by("-pk")
        .values_list("actual", "revised")[:100]
    )
    samples = 0
    for i, (locations, revised) in enumerate(history):
        weight = (2 if revised else 1) * (0.97**i)
        samples += 1
        for pick in locations:
            counts[pick["bin"]] += weight / len(locations)
    date = timezone.localdate()
    picks = StockPosting.objects.filter(
        position__lot__contract=contract,
        position__lot__product=p,
        event__kind="pick",
        quantity__lt=0,
        event__at__date__gte=date - timedelta(days=29),
    ).count()
    return counts, samples, picks


def facts(r):
    contract = r.lot.contract
    p = r.lot.product
    house = contract.warehouse
    c.applicable(contract)
    src = r.position
    ensure(
        src
        and src.condition == "free"
        and not src.locked
        and src.bin.state == "open"
        and src.available == r.accepted - r.stowed
        and src.available > 0,
        "请核对质检后的可上架数量。",
    )
    ensure(c.usable(src, pick=False), "请核实商品效期、状态和可用数量。")
    rooms = ledger.loads(StockPosition.objects.filter(bin__warehouse=house, bin__usage__in=DEST))
    counts, history, picks = experience(contract, p)
    bins = []
    unit = Decimal(1) if src.lot.serial else Decimal("0.001")
    for b in house.bins.filter(state="open", usage__in=DEST).order_by("pk"):
        load = rooms[b.pk]
        try:
            ledger.capacity(b, p, unit, load)
        except ValidationError:
            continue
        n = max_units(b, load, p)
        if n < unit:
            continue
        bins.append(
            dict(
                bin=b.pk,
                code=b.code,
                room=n,
                distance=distance(src.bin, b),
                same=p.pk in load.skus,
                priority=b.priority,
                forward=b.usage == "pick",
                votes=counts[b.pk],
                version=b.version,
            )
        )
    support = sum(counts.values())
    for b in bins:
        b["affinity"] = (b["votes"] + 1 / max(1, len(bins))) / (support + 1)
    return bins, history, picks, src


def propose(r, features, method):
    bins, samples, picks, src = features
    left = src.available

    def score(row):
        proximity = 1 / (1 + row["distance"] / 8)
        density = float(min(1, left / row["room"]))
        affinity = row["affinity"]
        speed = picks / (picks + 8) if row["forward"] else 0
        same = int(row["same"])
        rank = 1 / (1 + row["priority"] / 100)
        mix = {
            "balanced": (0.20, 0.15, 0.2, 0.20, 0.17, 0.08),
            "distance": (0.77, 0.02, 0.05, 0.05, 0.06, 0.05),
            "density": (0.08, 0.24, 0.07, 0.03, 0.55, 0.03),
        }[method]
        quality = sum(
            x * y
            for x, y in zip((proximity, density, affinity, speed, same, rank), mix, strict=True)
        )
        return (row["room"] < left, -quality, row["priority"], row["code"])

    shared = bool(
        src.plate
        and StockPosition.objects.filter(workspace=src.workspace, plate=src.plate, state="active")
        .exclude(pk=src.pk)
        .exists()
    )
    places = []
    for row in sorted(bins, key=score):
        amount = min(left, row["room"])
        places.append(
            {
                "bin": row["bin"],
                "quantity": num(amount),
                "plate": src.plate if not shared and amount == src.quantity else "",
            }
        )
        left -= amount
        if left == 0 or len(places) >= 40:
            break
    if left > 0:
        return None
    signature = canonical_digest(
        r.pk,
        r.version,
        src.pk,
        src.version,
        num(src.available),
        method,
        bins,
        samples,
        picks,
        places,
    )
    return dict(method=method, snapshot=signature, places=places)


def plan(r):
    features = facts(r)
    bins, samples, picks, src = features
    by_id = {x["bin"]: x for x in bins}
    options = []
    seen = set()
    for method, caption in METHODS.items():
        result = propose(r, features, method)
        if not result:
            continue
        rows = result["places"]
        key = canonical_digest(rows)
        if key in seen:
            continue
        seen.add(key)
        selected = [by_id[x["bin"]] for x in rows]
        travel = sum(x["distance"] for x in selected)
        changes = sum(x["same"] for x in selected)
        reason = [
            f"{len(rows)} 个货位 · 巷列层距离分 {travel} · {changes} 个货位已有同 SKU",
            f"{len(rows)} bins · travel score {travel} · {changes} co-located slots",
        ]
        section = table(
            "建议货位|Suggested slots",
            [
                "货位|Bin",
                "分配数量|Units",
                "剩余容量（件）|Capacity (units)",
                "距离分|Distance",
                "历史偏好|Prior share",
                "同品|Same SKU",
            ],
            [
                (
                    x["code"],
                    v["quantity"],
                    num(x["room"]),
                    x["distance"],
                    f"{100 * x['affinity']:.1f}%" if samples else "—",
                    x["same"],
                )
                for x, v in zip(selected, rows, strict=True)
            ],
        )
        meta = group(
            "依据|Evidence",
            [
                ("该货主同品上架记录|Matching placements", samples),
                ("近 30 天拣货次数|Picks in 30 days", picks),
                ("当前货位|Source", src.bin.code),
            ],
        )
        options.append(option(caption, reason, result, [meta, section]))
    ensure(options, "没有可完整容纳该批的储存或拣货位。请调整容量或分批处理。")
    return suggestions(
        "putaway",
        options,
        "先核实容量、温度、货主和品类。再按近期拣选、同货主同品的上架选择、距离和同品归位排序。无历史时不偏向任何货位。拆分时请核实新容器标识。|Check constraints, then rank by picking frequency, learned location preferences, travel and consolidation. Cold starts use a uniform prior. Verify labels when splitting.",
    )


def apply(board, r, d):
    features = facts(r)
    method = d["method"]
    manual = method == "manual"
    prior = None if manual else propose(r, features, method)
    if not manual and (not prior or prior["snapshot"] != d["snapshot"]):
        raise Conflict("到货或货位依据已变化，请重新推演。")
    rows = d["places"]
    actual = [
        {"bin": x["bin"].pk, "quantity": num(x["quantity"]), "plate": x["plate"]} for x in rows
    ]
    revised = not prior or prior["places"] != actual
    ensure(not revised or d["reason"], "请记录人工选位或修正的原因。")
    ensure(len({x["bin"] for x in actual}) == len(rows), "同一货位请合并为一行。")
    quantity = sum(x["quantity"] for x in rows)
    ensure(0 < quantity <= r.accepted - r.stowed, "请核对已接收和已上架数量。")
    ensure(
        r.lot.expiry is None or r.lot.expiry >= c.today(r.lot.contract.warehouse, d["at"]),
        "请先处理过期库存。",
    )
    event = ledger.begin(board, r.lot.contract, "putaway", d["at"], d["evidence"], RECEIPTS, r)
    for x in rows:
        ensure(x["bin"].usage in ("pick", "reserve"), "请选择拣货或储存位。")
        ledger.relocate(board, event, r.position, x["bin"], x["quantity"], plate=x["plate"])
    board.add(
        PutawayRecord,
        receipt=r,
        event=event,
        method=method,
        recommendation=prior["places"] if prior else [],
        actual=actual,
        revised=revised,
        reason=d["reason"],
    )
    total = r.stowed + quantity
    revise(r, stowed=total, state="done" if total == r.accepted else "stow")
    revise(r.line.notice)
    tasks(board, r.line.notice, r)

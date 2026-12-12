# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Choose eligible bins with an explainable, bounded activity and discrepancy score."""

from collections import Counter, defaultdict
from datetime import timedelta

from django.db.models import Count
from django.utils import timezone

from ..access import Conflict, revise
from ..boards.base import note, option, suggestions, table
from ..boards.freight import canonical_digest, ensure
from . import common as c
from .models import CountBook, CountEntry, CountSlot, StockPosition, StockPosting

SLUG = "stock-counts"
OMIT = {
    "locked": "在盘或停用|Counting or blocked",
    "stock": "包含受限或多货主实物|Restricted or mixed custody",
    "commitment": "已占用|Committed",
    "size": "超过单次行数|Above line limit",
    "empty": "无在库行|No stock rows",
}


def history(cn, ids):
    counts = Counter()
    issues = Counter()
    last = {}
    q = (
        CountSlot.objects.filter(bin_id__in=ids, book__contract=cn, book__state="done")
        .select_related("book")
        .order_by("-book__reviewed")
    )
    for row in q:
        if counts[row.bin_id] < 12:
            counts[row.bin_id] += 1
            issues[row.bin_id] += int(row.bin.code in row.book.scores.get("variances", []))
            last.setdefault(row.bin_id, row.book.reviewed)
    start = timezone.now() - timedelta(days=28)
    moves = (
        StockPosting.objects.filter(
            position__bin_id__in=ids, position__lot__contract=cn, event__at__gte=start
        )
        .exclude(quantity=0)
        .values("position__bin_id")
        .annotate(n=Count("pk"))
        .order_by()
    )
    return counts, issues, last, {entry["position__bin_id"]: entry["n"] for entry in moves}


def excluded(b, positions, cn):
    if b.counting or b.expected_id or b.state != "open":
        return "locked"
    if not positions:
        return "empty"
    if any(p.reserved or p.locked for p in positions):
        return "commitment"
    if any(
        p.lot.contract_id != cn.pk
        or p.lot.bond_id
        or p.condition != "free"
        or p.lot.state != "active"
        for p in positions
    ):
        return "stock"
    return ""


def plan(d):
    cn = d["contract"]
    c.applicable(cn)
    q = cn.warehouse.bins.filter(usage__in=c.PICKABLE)
    if d["zone"]:
        q = q.filter(zone=d["zone"])
    if d["bin"]:
        q = q.filter(pk=d["bin"].pk)
    bins = list(q.order_by("code"))
    ids = [b.pk for b in bins]
    day = c.today(cn.warehouse)
    counts, issues, last, moves = history(cn, ids)
    positions = defaultdict(list)
    for p in (
        StockPosition.objects.filter(bin_id__in=ids, state="active")
        .select_related(*c.ACTIVE)
        .order_by("pk")
    ):
        positions[p.bin_id].append(p)
    skipped = Counter()
    candidates = []
    for b in bins:
        rows = positions[b.pk]
        omit = excluded(b, rows, cn)
        if omit:
            skipped[omit] += 1
            continue
        prior = last.get(b.pk)
        elapsed = max(0, (day - c.today(cn.warehouse, prior)).days) if prior else None
        frequency = moves.get(b.pk, 0)
        error_rate = (issues[b.pk] + 1) / (counts[b.pk] + 5)
        overdue = min(1, elapsed / d["interval"]) if prior else 1
        score = round(45 * overdue + 35 * error_rate + 20 * min(1, frequency / 60), 2)
        candidates.append(
            dict(
                score=score,
                bin=b.pk,
                code=b.code,
                version=b.version,
                days=elapsed,
                moves=frequency,
                issues=issues[b.pk],
                history=counts[b.pk],
                lines=len(rows),
                versions=[[x.pk, x.version, x.lot.version] for x in rows],
            )
        )
    selected = []
    size = 0
    for row in sorted(candidates, key=lambda x: (-x["score"], x["code"])):
        if size + row["lines"] > 300:
            skipped["size"] += 1
            continue
        selected.append(row)
        size += row["lines"]
        if len(selected) == d["limit"]:
            break
    info = dict(
        contract=cn.pk,
        terms=cn.version,
        day=str(day),
        interval=d["interval"],
        bins=selected,
        skipped=dict(skipped),
    )
    return info, canonical_digest(info), positions


def evidence(info):
    return table(
        "选位依据|Priority factors",
        [
            "库位|Bin",
            "优先分|Score",
            "距上次天数|Days since",
            "近 28 天出入|Movements",
            "差异 / 盘点|Variance / counts",
            "库存行|Rows",
        ],
        [
            [
                row["code"],
                str(row["score"]),
                row["days"] if row["days"] is not None else "—",
                row["moves"],
                f"{row['issues']} / {row['history']}",
                row["lines"],
            ]
            for row in info["bins"]
        ],
    )


def recommend(d):
    data, token, _ = plan(d)
    values = dict(
        contract=d["contract"].pk,
        zone=d["zone"],
        bin=d["bin"].pk if d["bin"] else None,
        limit=d["limit"],
        interval=d["interval"],
        snapshot=token,
    )
    reasons = table(
        "未入选|Excluded",
        ["原因|Reason", "库位数|Bins"],
        [[OMIT[k].split("|"), v] for k, v in data["skipped"].items()],
    )
    return suggestions(
        "new",
        [
            option(
                "风险优先盘点|Risk-ranked count",
                d["contract"].warehouse.code,
                values,
                [evidence(data), reasons],
            )
        ]
        if data["bins"]
        else [],
        "45% 盘点间隔，35% 最近 12 次的平滑差异率，20% 库存活动。只选可完整锁定的有货库位。|45% interval, 35% smoothed variance over 12 counts and 20% recent movements. Only complete lockable bins.",
        []
        if data["bins"]
        else [
            note(
                [
                    "当前无符合条件的库位。"
                    + "，".join(
                        OMIT[k].split("|")[0] + " " + str(v) for k, v in data["skipped"].items()
                    ),
                    "No eligible bins. "
                    + ", ".join(
                        OMIT[k].split("|")[1] + " " + str(v) for k, v in data["skipped"].items()
                    ),
                ],
                "warning",
            )
        ],
    )


def start(board, d):
    info, token, positions = plan(d)
    if token != d["snapshot"]:
        raise Conflict("选定货位或库存已变化，请重新评估。")
    cn = d["contract"]
    ensure(info["bins"] and c.today(cn.warehouse) <= d["due"], "请选择有效货位和盘点日期。")
    book = board.add(
        CountBook,
        "CC",
        contract=cn,
        worker=d["worker"],
        author=board.req.member,
        due=d["due"],
        evidence=d["evidence"],
        scores=info,
    )
    for row in info["bins"]:
        items = positions[row["bin"]]
        b = items[0].bin
        board.add(CountSlot, bin=b, book=book)
        revise(b, counting=True)
        for pos in items:
            board.add(CountEntry, book=book, position=pos, expected=pos.quantity)
            revise(pos, locked=True)
    return book

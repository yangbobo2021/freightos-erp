# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Build a local budget proposal from actual, confirmed disbursements."""

from collections import defaultdict
from decimal import Decimal
from statistics import median

from ..boards.base import cell, label, route, table
from ..boards.freight import digest
from ..money import cash, formatted
from .ledger import ACCOUNTING, ACCOUNTS, total
from .models import AgencyAccount, AgencyReview


def key(row):
    return row["side"], " ".join(row["label"].casefold().split())


def evidence(a):
    q = AgencyAccount.objects.filter(
        workspace=a.workspace,
        principal=a.principal,
        kind=a.kind,
        currency=a.currency,
        state__in=["final", "allocated", "settled"],
    ).exclude(pk=a.pk)
    if a.call_id:
        q = q.filter(call__port=a.call.port)
    if a.voyage_id:
        q = q.filter(voyage__schedule=a.voyage.schedule)
    earlier = list(q.order_by("-finalized", "-pk")[:36])
    if len(earlier) < 3:
        return None
    docs = {
        (r.account_id, r.revision): r.snapshot
        for r in AgencyReview.objects.filter(
            account__in=earlier, kind="actual", decision="accepted"
        )
    }
    examples = defaultdict(list)
    labels = {}
    trace = []
    for old in earlier:
        data = docs[old.pk, old.revision]
        amounts = defaultdict(Decimal)
        for row in data["rows"]:
            if row["side"] not in ACCOUNTING:
                continue
            k = key(row)
            labels.setdefault(k, row["label"])
            amounts[k] += Decimal(row["value"])
        trace.append(
            dict(id=old.pk, number=old.number, revision=old.revision, date=str(old.finalized))
        )
        for k, value in amounts.items():
            examples[k].append(value)
    samples = []
    for k, amounts in examples.items():
        if len(amounts) < 3 or len(amounts) * 2 < len(earlier):
            continue
        middle = median(amounts)
        samples.append(
            dict(
                side=k[0],
                label=labels[k],
                median=formatted(cash(middle, a.currency), a.currency),
                n=len(amounts),
                low=formatted(min(amounts), a.currency),
                high=formatted(max(amounts), a.currency),
                mad=formatted(
                    cash(median([abs(q - middle) for q in amounts]), a.currency), a.currency
                ),
            )
        )
    if not samples:
        return None
    samples.sort(key=lambda s: (-s["n"], s["side"], s["label"]))
    return dict(sample=trace, currency=a.currency, groups=samples[:100], model="mandate-median-v1")


def plan(a, base):
    rows = [
        dict(
            key=str(n),
            label=g["label"],
            side=g["side"],
            currency=a.currency,
            fx="1",
            original=g["median"],
            source="",
        )
        for n, g in enumerate(base["groups"], 1)
    ]
    values = total([dict(row, value=row["original"]) for row in rows], a.currency, a.commission)
    requested = max(0, Decimal(values["balance"]))
    return dict(rows=rows, requested=formatted(requested, a.currency), snapshot=digest(base))


def show(base, rows=None):
    if not base:
        return None
    totals = defaultdict(Decimal)
    for row in rows or []:
        totals[key(row)] += Decimal(row["value"])
    c = base["currency"]
    return table(
        "同类决算基准|Comparable actuals",
        [
            "类型|Flow",
            "项目|Item",
            "样本|Count",
            "最低|Low",
            "最高|High",
            "中位数|Median",
            "绝对中位差|MAD",
            *(["本次|Current", "较中位数|Change"] if rows else []),
        ],
        [
            [
                label(ACCOUNTING[r["side"]]),
                r["label"],
                r["n"],
                r["low"],
                r["high"],
                r["median"],
                r["mad"],
                *(
                    [
                        formatted(totals[key(r)], c),
                        formatted(totals[key(r)] - Decimal(r["median"]), c),
                    ]
                    if rows
                    else []
                ),
            ]
            for r in base["groups"]
        ],
    )


def sources(base):
    return table(
        "参考原件|Comparable accounts",
        ["决算|Account", "版次|Edition", "核定日|Date"],
        [
            [cell(r["number"], route(ACCOUNTS, r["id"])), r["revision"], r["date"]]
            for r in base["sample"]
        ],
    )

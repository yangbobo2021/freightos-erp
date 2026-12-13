# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Rank comparable group differences on both periods without implying a cause."""

import re
from decimal import Decimal
from urllib.parse import urlencode

from ..boards.forms import pair

REQUESTED = re.compile(
    r"变化|变动|环比|增减|涨跌|增加|减少|增长|涨了|跌了|差异最大|为何|为什么|变化最大|哪些拖累|贡献最大|\b(?:change[sd]?|moving|movers?|variance|difference|drivers?|increases?|decreases?|grew|growth|decline|drop|why)\b",
    re.I,
)


def change(row):
    now, before = row["current"]["value"], row["previous"]["value"]
    return None if now is None or before is None else Decimal(now) - Decimal(before)


def explain(q, args, result, current, previous, route, title, show, sample):
    t = q.t
    metric = args.metric
    rows = result["groups"]
    additive = metric.mode in {"count", "sum"}
    pct = metric.mode in {"rate", "ratio"}
    unit = t(" 个百分点", " pp") if pct else pair(metric.unit)[int(q.en)]

    def signed(value):
        if value is None:
            return t("不可比较", "Unavailable")
        if not value:
            value = abs(value)
        text = ("+" if value > 0 else "") + format(value, "f")
        if metric.monetary:
            return unit + " " + text
        return text + unit

    total = change(dict(current=current, previous=previous))
    paired = [(x, change(x)) for x in rows]
    comparable = [(x, v) for x, v in paired if v is not None]
    missing = len(rows) - len(comparable)
    ranked = sorted(
        ((row, value) for row, value in comparable if value != 0),
        key=lambda x: (-abs(x[1]), x[0]["label"].casefold(), x[0]["key"]),
    )
    notes = []
    summary = t("较上期 ", "Period change ") + signed(total)
    if total is None:
        notes.append(
            t(
                "总体至少一期缺少可比较样本。",
                "At least one period lacks a comparable overall sample.",
            )
        )
    if additive and total is not None and not missing and sum(v for _, v in comparable) == total:
        rises = sum((v for _, v in ranked if v > 0), Decimal(0))
        falls = sum((v for _, v in ranked if v < 0), Decimal(0))
        summary += t(
            f" · 增加合计 {signed(rises)} · 减少合计 {signed(falls)}",
            f" · Increases {signed(rises)} · Decreases {signed(falls)}",
        )
    elif pct:
        notes.append(
            t(
                "分组按百分点差排列。各组分母不同，不可相加。",
                "Groups are ranked by percentage-point changes. Denominators differ. Do not add group differences.",
            )
        )
    else:
        notes.append(
            t(
                "分别比较每组，不汇总组间差值。",
                "Each group is compared separately. Differences are not added.",
            )
        )
    summary += t(
        f"\n有变化的分组 {len(ranked)} / {len(rows)}",
        f"\nGroups with a change {len(ranked)} / {len(rows)}",
    )
    if missing:
        summary += t(f" · 样本不足 {missing} 组", f" · {missing} without comparable data")
    if ranked:
        notes.append(
            t(
                "按变化绝对值排列，最多展示 8 组。业务原因需核对两期明细。",
                "Up to 8 groups by absolute change. Check both periods before inferring causes.",
            )
        )

    def segment(row, prior=False):
        scope = {**result["scope"], "segment": row["key"]}
        if prior:
            scope.update(from_on=result["previous_from"], through=result["previous_through"])
        return route + urlencode(scope)

    details = []
    for row, value in ranked[:8]:
        first = show(row["previous"])
        second = show(row["current"])
        note = (
            t("上期 ", "Prior ")
            + first
            + " ("
            + sample(row["previous"])
            + ") → "
            + t("本期 ", "Current ")
            + second
            + " ("
            + sample(row["current"])
            + ")"
        )
        details.append(
            dict(
                label=title(q, args.group, row["label"]),
                value=signed(value),
                note=note,
                to=segment(row),
                prior=segment(row, True) if row["previous_count"] else "",
            )
        )
    return summary, notes, details

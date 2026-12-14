# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Explicit adjustments to a previously signed report scope."""

import re

from rest_framework.exceptions import ValidationError

from . import constraints, intents, periods, variance

SPECIFIC = re.compile(r"(?:明细|来源|(?:查看|展开)记录)|\b(?:details?|sources?|records?)\b", re.I)
REFRESH = re.compile(
    r"(?:重新核对|重算|刷新(?:数据)?|再查一次|再看一次|refresh(?: results)?|recalculate|check again|run again|repeat)[?!.。]?",
    re.I,
)
CLEARABLE = (
    "direction",
    "mode",
    "lane",
    "owner",
    "team",
    "customer",
    "party",
    "carrier",
    "vessel",
    "voyage",
    "origin",
    "destination",
    "from_country",
    "to_country",
    "category",
    "equipment",
    "incoterm",
    "stage",
    "item",
    "event",
)
REMOVE = {
    k: re.compile(
        r"(?:去掉|清除|取消|移除|去除|所有|全部|不限|不再限制|不分)(?:对)?(?:的)?\s*(?:"
        + intents.GROUPS[k]
        + r")(?![数率])(?:的)?(?:限制|筛选|条件)?"
        + r"|\b(?:all|any|(?:clear|remove|drop)(?: the)?)\s+(?:"
        + intents.GROUPS[k]
        + r")(?:\s+filter)?\b",
        re.I,
    )
    for k in CLEARABLE
}
# Longest labels take precedence, e.g. destination country before destination.
ORDER = sorted(
    CLEARABLE, key=lambda k: (k not in ("from_country", "to_country"), -len(REMOVE[k].pattern))
)
UNSUPPORTED = re.compile(
    r"按国家|按港口|按城市|按地区|按时间段|同比|未开票(?:的)?客户|订舱准点率|回款率|收款率|付款率|"
    r"\bby (?:country|region|city|port)\b|booking punctuality|collection rate",
    re.I,
)


def edits(text):
    drop = set()
    for key in ORDER:
        if key == "direction" and "进出口" in text:
            continue
        text, n = REMOVE[key].subn(" ", text)
        if n:
            drop.add(key)
    return text, drop


def can_continue(q, text, marked, groups, drop):
    from . import filters

    if UNSUPPORTED.search(marked):
        return False
    if groups or drop or filters.CLEAR.search(marked) or intents.QUOTED.search(text):
        return True
    if (
        REFRESH.fullmatch(marked.strip())
        or SPECIFIC.search(marked)
        or variance.REQUESTED.search(marked)
    ):
        return True
    if (
        filters.NATIVE.search(marked)
        or filters.currencies(marked)
        or constraints.LANE.search(marked)
        or constraints.MINE.search(marked)
        or constraints.TERMS.search(marked)
        or constraints.COUNTRY.search(marked)
        or constraints.POINT.search(marked)
    ):
        return True
    if any(
        intents.matching(v, marked)
        for v in (intents.BY, intents.MODES, intents.DIRECTIONS, intents.CARGO)
    ):
        return True
    return bool(
        periods.parse(q, marked, forward=q.prior.get("query", {}).get("report") == "forward")
    )


def check(q, marked, drop, selections):
    if UNSUPPORTED.search(marked):
        raise ValidationError(
            q.t(
                "这项条件有歧义。请指定可核实的指标或分组，例如起运国或目的国。",
                "That condition is ambiguous. Choose an available measure or group such as origin or destination country.",
            )
        )
    if set(drop).intersection(selections):
        raise ValidationError(
            q.t(
                "同一条件不能同时取消和重新指定，请分两次查询。",
                "A filter cannot be removed and set in the same request.",
            )
        )


COUNTRY_GROUP = re.compile(r"按国家(?:或地区)?(?:分组)?|\bby country\b", re.I)


def choose_country(q, text, marked, old):
    match = COUNTRY_GROUP.search(marked)
    if not match or len(text) > 140:
        return
    choices = (
        ("By origin country", "By destination country")
        if match[0].isascii()
        else ("按起运国", "按目的国")
    )
    return q.result(
        q.t("要按起运国还是目的国分组？", "Group by origin country or destination country?"),
        q.t("选择国家口径", "Choose which country"),
        scope=q.prior if old else None,
        options=[text[: match.start()] + s + text[match.end() :] for s in choices],
    )

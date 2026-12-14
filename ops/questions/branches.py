# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Answer questions about an explicitly chosen set of offices, never an inferred group."""

import re
from datetime import date, timedelta
from decimal import Decimal
from urllib.parse import urlencode

from rest_framework.exceptions import ValidationError

from ..metrics.captions import caption
from ..regions import master_data
from ..report_read import consistent_read
from . import filters, intents, periods

START = re.compile(
    r"分支对照|分支比较|(?:跨|各|多|按|哪些|哪家|哪个)(?:个)?(?:分支|办事处|分公司)|"
    r"\b(?:by|across|compare|which|all|between|multiple|selected) (?:our |the )?(?:branches|offices|branch|office)\b",
    re.I,
)
REGION = re.compile(r"地区|区域|所在地|\b(?:location|regions?|countries|country)\b", re.I)
OVERALL = ("above", "below")
ORDER = {
    "above": r"高于(?:所选)?整体|高于总体|\babove (?:the )?(?:overall|total)(?: (?:rate|average|value))?\b",
    "below": r"低于(?:所选)?整体|低于总体|\bbelow (?:the )?(?:overall|total)(?: (?:rate|average|value))?\b",
    "high": r"最高|最大值|最多(?!变化)|排名第一|\b(?:highest|largest value|greatest value|most jobs)\b",
    "low": r"最低|最少|最小值|\b(?:lowest|fewest)\b",
    "drop": r"降幅|下降|减少|下滑|跌幅|降得|\b(?:drop|drops|declined?|decreases?|declines?|fell|fall)\b",
    "rise": r"涨幅|上升|增加|增长|增幅|升得|\b(?:rise|rises|rose|increases?|growth|grew)\b",
}
COMMON = re.compile(
    r"本期|上期|环比|相比|对比|比较|对照|查看|改成|换成|改为|改看|继续|只看|重新|核对|刷新|"
    r"按|哪[个些家]?|变化|变动|差异|最大|最大值|最少|明显|显著|排名|排序|最多|(?:各|跨|多)?(?:分支(?:机构)?|办事处|分公司)|"
    r"所选|当前|这几家|地区|区域|所在地|多少|如何|情况|表现|再查|更新|来源|记录|明细|数据|请问|请|了|看|的|是|呢|有|在|和|"
    r"\b(?:in|on|the|this|a|at|by|among|across|of|for|with|show|me|and|compared?|which|what|"
    r"is|are|did|has|have|had|was|were|how|many|much|now|current|period|change[sd]?|"
    r"biggest|largest|most|least|branches|branch|offices?|locations?|region[s]?|countries|country|"
    r"selected|results?|please|instead|to|switch|check|again|review|differences?|comparison|refresh|"
    r"records?|sources?|details?|data|ranking|rank|update|recalculate)\b|[\s.。,，?？!！·、]+",
    re.I,
)
SPECIAL = {
    "ocean.automation": r"(?:海运订舱)?自动提交(?:占比|比例|率)|(?:sea |ocean )?(?:booking )?automation rate|automated submissions",
    "ocean.manual_share": r"(?:海运订舱)?人工提交(?:占比|比例|率)|(?:(?:sea|ocean) booking )?manual submission (?:share|rate)",
    "ocean.manual_reply": r"(?:海运订舱)?人工回复(?:占比|比例|率)|(?:(?:sea|ocean) booking )?manual reply (?:share|rate)",
    "ocean.manual": r"(?:海运订舱)?人工提交(?:数|量)?|manual submissions",
    "ocean.unknown": r"(?:海运订舱)?提交方式未知|unknown channel",
    "ocean.auto_reply": r"(?:海运订舱)?自动回复(?:占比|比例|率)|(?:(?:sea|ocean) booking )?automated repl(?:ies|y (?:share|rate))",
}


def name(q, string):
    a, sep, b = string.partition("|")
    return b if q.en and sep else a


def problem(q):
    return ValidationError(
        q.t(
            "请一次核对一个指标、期间或排名。变更机构或其他筛选请回到分支对照。",
            "Check one measure, period or ranking at a time. Change offices or filters on the comparison page.",
        )
    )


def interpret(q, text, prior, specs):
    params = prior.copy()
    specified = intents.measure(text)
    future = any(key.startswith("forward.") for key in specified) or (
        prior["report"] == "forward" and not specified
    )
    dates, words = periods.recognize(q, text, forward=future)
    if re.search(r"上期|\b(?:previous|prior|last) period\b", words, re.I):
        if dates or re.search(r"本期|\b(?:this|current) period\b", words, re.I):
            raise problem(q)
        start = date.fromisoformat(prior["from_on"])
        width = date.fromisoformat(prior["through"]) - start + timedelta(days=1)
        dates = dict(from_on=str(start - width), through=str(start - timedelta(days=1)))
        words = re.sub(r"上期|\b(?:previous|prior|last) period\b", " ", words, flags=re.I)
    params.update(dates)
    regional = bool(REGION.search(words))
    words = re.sub(r"下降最多|降得最多|减少最多|下滑最多", "降幅最大", words)
    words = re.sub(r"增加最多|增长最多|上升最多|升得最多", "增幅最大", words)
    sort = [k for k, v in ORDER.items() if re.search(v, words, re.I)]
    if len(sort) > 1:
        raise problem(q)
    order = sort[0] if sort else "change"
    if sort:
        words = re.sub(ORDER[order], " ", words, flags=re.I)
    targets = []
    for k, expression in SPECIAL.items():
        if re.search(expression, words, re.I):
            targets.append(k)
            words = re.sub(expression, " ", words, flags=re.I)
    targets = list(dict.fromkeys([*targets, *intents.measure(words)]))
    # A plain measurement asks about this period. Ranking a change
    # requires comparable observations in the prior period as well.
    if (
        targets
        and not sort
        and not re.search(r"变化|变动|环比|\b(?:change[sd]?|growth)\b", words, re.I)
    ):
        order = "high"
    if len(targets) > 1:
        raise problem(q)
    remaining = intents.residual(words)
    codes = filters.currencies(remaining)
    if len(codes) > 1:
        raise problem(q)
    if targets:
        report, metric = targets[0].split(".")
        if (
            report == "volume"
            and metric == "jobs"
            and (
                intents.matching(intents.MODES, words)
                or intents.matching(intents.DIRECTIONS, words)
            )
        ):
            raise problem(q)
        if report not in specs:
            raise problem(q)
        if report != prior["report"]:
            if any(k.startswith("f_") and k[2:] not in specs[report].dimensions for k in params):
                raise problem(q)
            if prior["by"] not in specs[report].dates:
                params.pop("by", None)
            if not specs[report].financial:
                params.pop("currency", None)
        params.update(report=report, metric=metric)
    if codes:
        code = next(iter(codes))
        if not specs[params["report"]].financial:
            raise problem(q)
        params["currency"] = code
        remaining = re.sub(r"(?<![A-Za-z])" + code + r"(?![A-Za-z])", " ", remaining, flags=re.I)
        for symbol, key in {**filters.SYMBOLS, "RMB": "CNY"}.items():
            if key == code:
                remaining = remaining.replace(symbol, " ")
    if COMMON.sub("", remaining).strip():
        raise problem(q)
    if not (
        targets
        or dates
        or sort
        or codes
        or regional
        or re.search(
            r"变化|对比|对照|差异|来源|刷新|重新|核对|明细|\b(?:compare|changes?|changed|differences?|sources?|refresh|check|recalculate|details?)\b",
            text,
            re.I,
        )
    ):
        raise problem(q)
    return params, regional, order


def stats(row, key):
    return row["previous"]["measures"][key], row["current"]["measures"][key]


def ranking(data, key, regional, order):
    rows = []
    omitted = 0
    for entry in data["regions" if regional else "offices"]:
        old, cur = stats(entry, key)
        if order in OVERALL:
            distance = entry["vs_total"][key]
            if distance is None:
                omitted += 1
            else:
                gap = Decimal(distance)
                if (order == "above" and gap > 0) or (order == "below" and gap < 0):
                    rows.append((abs(gap), gap, entry))
            continue
        if cur["value"] is None or order not in ("high", "low") and old["value"] is None:
            omitted += 1
            continue
        change = Decimal(cur["value"]) - Decimal(old["value"]) if old["value"] is not None else None
        if order == "drop" and change >= 0 or order == "rise" and change <= 0:
            continue
        value = (
            Decimal(cur["value"])
            if order in ("high", "low")
            else -change
            if order == "drop"
            else abs(change)
        )
        rows.append((value, change, entry))
    rows.sort(key=lambda row: row[0], reverse=order != "low")
    return rows, omitted


@consistent_read
def answer(q, text):
    from ..metrics.branches import SPECS, compare, roster

    t = q.t
    prior = q.prior.get("branches")
    if not prior:
        offices = roster(q.req)
        if len(offices) < 2:
            raise ValidationError(
                t("当前没有两处可对照的机构。", "Fewer than two eligible offices are available.")
            )
        return q.result(
            t(
                "请先选择同一公司下要对照的机构、指标和期间，再在分支对照中提问。",
                "Choose the offices, measure and dates in Office comparison, then ask from there.",
            ),
            t("分支对照", "Office comparison"),
            to="/analytics/branches",
        )
    params, regional, order = interpret(q, text, prior, SPECS)
    data = compare(q.req, params)
    scope = data["scope"]
    same = scope == prior
    changed = same and data["digest"] != q.prior["digest"]
    key = scope["metric"]
    report = data["report"]
    metric = next(m for m in report["measures"] if m["key"] == key)
    unit = name(q, metric["unit"])
    title = name(q, metric["title"])
    area = t("地区", "regions") if regional else t("机构", "offices")
    supported = key in data["offices"][0]["vs_total"]
    if order in OVERALL and not supported:
        raise ValidationError(
            t(
                "请选择比例或平均数与整体比较。",
                "Select a rate or mean to compare with the overall result.",
            )
        )
    rows, omitted = ranking(data, key, regional, order)
    link = "/analytics/branches?" + urlencode(scope)
    point = t(" 个百分点", " pp") if unit == "%" else (" " + unit if unit else "")

    def show(stat):
        if stat["value"] is None:
            return t("无样本", "No sample")
        base = stat.get("denominator")
        suffix = f" ({stat['sum']} / {base})" if base else ""
        return stat["value"] + (" " + unit if unit else "") + suffix

    def label(item):
        if not regional:
            return " · ".join(filter(None, [item["code"], item["name"]]))
        country = item["country"]
        return master_data()["countries"].get(country, {}).get("en" if q.en else "zh", country)

    old, cur = stats(data, key)
    count = len(data["offices"])
    text = [
        f"{name(q, report['title'])} · {title} · {scope['from_on']} – {scope['through']}",
        t(
            f"所选 {count} 处，按{name(q, report['dates'][scope['by']])}。上期 {show(old)} → 本期 {show(cur)}。",
            f"{count} offices by {name(q, report['dates'][scope['by']])}. Previous {show(old)} → current {show(cur)}.",
        ),
    ]
    order_label = {
        "high": t("本期最高", "Highest this period"),
        "low": t("本期最低", "Lowest this period"),
        "above": t("高于整体最多", "Furthest above overall"),
        "below": t("低于整体最多", "Furthest below overall"),
        "change": t("变化幅度最大", "Largest absolute change"),
        "drop": t("降幅最大", "Largest drop"),
        "rise": t("增幅最大", "Largest increase"),
    }[order]
    proof = []
    for _, change, item in rows[:10]:
        before, now = stats(item, key)
        signed = (f"{change:+f}" + point) if change is not None else "—"
        current = order in ("high", "low")
        focus = "country=" + item["country"] if regional else "focus=" + str(item["id"])
        proof.append(
            dict(
                label=label(item),
                value=show(now) if current else signed,
                note=(show(now) + t(" · 整体 ", " · Overall ") + show(cur))
                if order in OVERALL
                else f"{show(before)} → {show(now)}",
                to=link + "&" + focus,
            )
        )
    if rows:
        tie = sum(x[0] == rows[0][0] for x in rows)
        names = "、" if not q.en else ", "
        winners = names.join(label(x[2]) for x in rows[: min(3, tie)])
        if tie > 3:
            winners += t(f" 等 {tie} 处", f" and {tie - 3} more")
        if order == "change" and rows[0][0] == 0:
            text.append(
                t("有可比数据的各处均无变化。", "No changes where both periods are comparable.")
            )
        else:
            first = proof[0]["value"]
            if order == "change" and tie > 1:
                first = f"{rows[0][0]:f}" + point
            text.append(f"{order_label} · {winners} · {first}")
    else:
        text.append(t("没有符合条件的可比结果。", "No comparable results match this request."))
    notes = []
    if changed:
        notes.append(
            t(
                "来源已变化，已按最新数据重算。",
                "Sources changed. Recalculated using current records.",
            )
        )
    if order in OVERALL:
        notes.append(
            t(
                "差距按本期值减去所选机构本期整体值计算。",
                "Current value minus the current overall value for the selected offices.",
            )
        )
    if omitted:
        notes.append(
            t(
                f"有 {omitted} 个{area}缺少样本，未列入排名。",
                f"{omitted} {area} without samples excluded from ranking.",
            )
        )
    if len(rows) > 10:
        notes.append(t("仅显示前十项。", "Showing the first ten results."))
    if metric["note"]:
        notes.append(name(q, metric["note"]))
    for k, v in scope.items():
        if k.startswith("f_"):
            col = k[2:]
            raw = next((x["label"] for x in data["facets"].get(col, []) if x["key"] == v), v)
            notes.append(name(q, report["dimensions"][col]) + " · " + caption(col, raw, q.en))
    notes.append(
        t(
            "按各处当地日，跨分支交接分别计数。上期 ",
            "Local dates. Handoffs count at both offices. Prior ",
        )
        + data["previous_from"]
        + " – "
        + data["previous_through"]
    )
    if "currency" in scope:
        notes.append(
            t(
                "仅按所选原币，未折算或做合并抵销。",
                "Selected currency only, with no conversion or inter-office eliminations.",
            )
        )
    return q.result(
        "\n".join(text),
        t("分支对照", "Office comparison") + " · " + title,
        scope=dict(branches=scope, digest=data["digest"]),
        to=link,
        notes=notes,
        rows=proof,
        comparison=True,
        changed=changed,
        options=[
            t("哪些分支下降最多？", "Which offices had the biggest drop?"),
            *(
                [t("哪些分支低于整体？", "Which offices are below the overall value?")]
                if supported
                else []
            ),
            t("按地区比较", "Compare by region"),
            t("本期最高？", "Highest this period?"),
            t("刷新对照", "Refresh comparison"),
        ],
    )

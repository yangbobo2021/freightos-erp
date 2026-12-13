# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Turn explicit language into validated report arguments without resolving free text as code."""

import re
import unicodedata

from rest_framework.exceptions import ValidationError

from ..airports import airport_code
from ..metrics.definitions import dim
from ..models import CURRENCIES, Customer
from ..movement import EQUIPMENT
from . import intents, periods

CODES = frozenset(k for k, _ in CURRENCIES)
UNITS = frozenset(k for k, _ in EQUIPMENT)
SYMBOLS = {
    "人民币": "CNY",
    "美元": "USD",
    "欧元": "EUR",
    "日元": "JPY",
    "英镑": "GBP",
    "港币": "HKD",
    "加元": "CAD",
    "澳元": "AUD",
}
LANE = re.compile(
    r"(?<![a-z0-9])([a-z]{3}|[a-z]{2}[a-z2-9]{3})\s*(?:到|至|—>|->|→|–|-|\bto\b)\s*([a-z]{3}|[a-z]{2}[a-z2-9]{3})(?![a-z0-9])",
    re.I,
)
EDIT = re.compile(
    r"改(?:查|为|成|看|按)|换(?:为|成|看|按)|去掉|取消|只看|仅看|呢[？?]?$|还是|重新核对|上个?月|本月|这周|这个月|明年|今日|今天|昨天|上周|本周|近\d+天|明细|来源|重算|刷新|筛选|列出|展开|更多|\b(?:by|instead|only|change|same|what about|refresh|show|break down|today|yesterday|last|this|sources?|details?)\b",
    re.I,
)
NATIVE = re.compile(
    r"原币|取消换算|(?:use |restore )?(?:native|original|source) currenc(?:y|ies)|no conversion",
    re.I,
)
CLEAR = re.compile(r"清除筛选|取消筛选|全部方式和方向|reset filters|all filters", re.I)
SET_GROUPS = {
    k: re.compile(intents.GROUP_PREFIX + "(?:" + v + ")", re.I) for k, v in intents.GROUPS.items()
}
CURRENCY_WORDS = re.compile(r"(?<![A-Z])([A-Z]{3})(?![A-Z])")
NEGATIVE = re.compile(
    r"排除|剔除|不要|不含|除了|除外|except|\bexclude\b|excluding|without|instead of|rather than|大于|小于|高于|低于|至少|[<>≥≤]",
    re.I,
)


def cleaned(text):
    return unicodedata.normalize("NFKC", text).strip()


def currencies(text):
    values = set(CURRENCY_WORDS.findall(text)) & CODES
    values.update(v for k, v in SYMBOLS.items() if k in text)
    if "RMB" in text or "人民币" in text:
        values.add("CNY")
    values.update(
        x.upper()
        for x in re.findall(
            r"(?<![A-Za-z])(usd|cny|jpy|eur|gbp|aud|cad|hkd)(?![A-Za-z])", text, re.I
        )
    )
    return values


def single(items, q):
    choices = tuple(dict.fromkeys(items))
    if len(choices) > 1:
        raise ValidationError(
            q.t(
                "同一条件出现多个值，请分别查询或按该维度分组。",
                "Multiple values for one filter. Ask separately or group by that dimension.",
            )
        )
    return choices[0] if choices else ""


def strip_groups(text):
    for phrase in sorted(SET_GROUPS.values(), key=lambda p: -len(p.pattern)):
        text = phrase.sub(" ", text)
    return text


def attributes(q, text):
    selections = {}
    for kind, name in intents.QUOTED.findall(text):
        name = name.strip()
        if not name:
            raise ValidationError(q.t("请填写名称。", "Specify a name."))
        key = kind.casefold()
        if key in ("客户", "customer", "client"):
            matches = list(Customer.objects.filter(workspace=q.ws, name__iexact=name)[:2])
            if len(matches) != 1:
                raise ValidationError(
                    q.t(
                        "未能唯一确定这家客户，请使用完整名称。",
                        "Use the exact name of one customer.",
                    )
                )
            column = "customer"
            value = str(matches[0].pk)
        elif key in ("承运人", "航司", "船公司", "carrier"):
            column = "carrier"
            value = dim(name)[0]
        else:
            column = "party"
            value = dim(name)[0]
        if column in selections and selections[column] != value:
            raise ValidationError(q.t("请一次指定一家单位。", "Select one name per dimension."))
        selections[column] = value
    return selections


def criteria(q, text, report, metric, group, old):
    markers = intents.QUOTED.sub(" ", text)
    if NEGATIVE.search(markers):
        raise ValidationError(
            q.t(
                "此查询不能可靠处理排除或阈值，请打开报表逐项筛选。",
                "Open the report to check exclusions or thresholds.",
            )
        )
    base = strip_groups(markers)
    route = LANE.findall(base)
    base = LANE.sub(" ", base)
    if re.search(
        r"(?:到|→|\bto\b)[^\s，。](?:港|机场)|(?:上海|宁波|北京|广州|东京|纽约|深圳|香港|汉堡|洛杉矶)(?:到|至)|\bfrom\s+[a-z]+\s+to\s+[a-z]+",
        base,
        re.I,
    ):
        raise ValidationError(
            q.t(
                "请用地点代码指定线路，例如 CNSHA 到 DEHAM。",
                "Use location codes for lanes, such as CNSHA to DEHAM.",
            )
        )
    if re.search(
        r"(?:客户|供应商|承运人|carrier|customer|supplier)\s*[:：]|[「“\"]|(?:客户|供应商|承运人|航司|船公司)\s*[a-z0-9]",
        base,
        re.I,
    ):
        raise ValidationError(
            q.t(
                "请用客户、承运人或往来方加双引号内的完整名称。",
                "Use customer, carrier or party followed by its full name in quotes.",
            )
        )
    old = old or {}
    keep = old.get("report") == report.key
    output = dict(report=report.key, metric=metric)
    if old.get("q") and not CLEAR.search(markers):
        output["q"] = old["q"]
    if keep and old.get("by"):
        output["by"] = old["by"]
    when = single(intents.matching(intents.BY, markers), q)
    if when:
        output["by"] = when
    if group:
        output["group"] = group
    elif old.get("group") in report.dimensions:
        output["group"] = old["group"]
    if re.search(r"最低|最少|升序|lowest|fewest|\basc\b", markers, re.I):
        output["sort"] = "low"
    elif not re.search(r"最多|最高|降序|highest|most|\bdesc\b", markers, re.I) and old.get("sort"):
        output["sort"] = old["sort"]
    dates = periods.parse(q, markers)
    if dates:
        output.update(dates)
    elif old.get("from_on") and old.get("through"):
        if old.get("grain"):
            output["grain"] = old["grain"]
        output.update(from_on=old["from_on"], through=old["through"])
    else:
        output.update(from_on=str(q.day.replace(day=1)), through=str(q.day))
    conditions = {}
    if old and not CLEAR.search(markers):
        conditions = {k[2:]: v for k, v in old.items() if k.startswith("f_")}
    if re.search(r"所有方式|全部方式|不限运输|all modes", base, re.I):
        conditions.pop("mode", None)
    if re.search(r"所有方向|全部方向|不限方向|all directions", base, re.I):
        conditions.pop("direction", None)
    conditions.update(attributes(q, text))
    for k, options in (
        ("mode", intents.MODES),
        ("direction", intents.DIRECTIONS),
        ("category", intents.CARGO),
    ):
        match = single(intents.matching(options, base), q)
        if match:
            if (
                k == "mode"
                and k not in report.dimensions
                and match == "air"
                and report.key in ("air", "flights")
            ):
                continue
            conditions[k] = match
    if re.search(r"进出口", base):
        raise ValidationError(
            q.t(
                "如需分开查看进出口，请指定进口、出口或按流向分组。",
                "Select import, export, or group by direction.",
            )
        )
    units = set(re.findall(r"(?<![A-Z0-9])([A-Z0-9]{2,10})(?![A-Z0-9])", base.upper())) & UNITS
    if key := single(sorted(units), q):
        conditions["equipment"] = key
    if codes := single(route, q):
        codes = [c.upper() for c in codes]
        if all(len(c) == 3 for c in codes):
            if conditions.get("mode", "air") != "air":
                raise ValidationError(
                    q.t(
                        "非空运请使用五位地点代码。",
                        "Use five-character locations for non-air routes.",
                    )
                )
            codes = [airport_code(c) for c in codes]
            conditions["mode"] = "air"
        if any(len(c) != 5 for c in codes):
            raise ValidationError(q.t("请核对地点代码。", "Check the location codes."))
        conditions["lane"] = "-".join(codes)
    if set(conditions) - set(report.dimensions):
        raise ValidationError(
            q.t(
                "该指标不支持所选筛选项，请清除筛选再试。",
                "Clear incompatible filters before changing to this measure.",
            )
        )
    output.update({"f_" + k: v for k, v in conditions.items()})
    currency = single(sorted(currencies(base)), q)
    if currency and not report.financial:
        raise ValidationError(
            q.t("该指标不按币种统计。", "This measure is not grouped by currency.")
        )
    if report.financial and (currency or old.get("currency")):
        output["currency"] = currency or old["currency"]
    if report.financial and old.get("valuation_on") and not NATIVE.search(markers):
        output["valuation_on"] = old["valuation_on"]
        if old.get("sheet"):
            output["sheet"] = old["sheet"]
    return output

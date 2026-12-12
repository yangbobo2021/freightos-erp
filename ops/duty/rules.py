# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Evaluate explicit, company-approved tariff measures for one goods item."""

import re
from collections import defaultdict
from decimal import ROUND_DOWN, ROUND_HALF_UP, ROUND_UP, Decimal, localcontext

from ..boards.forms import choice, code, count, number, text
from ..boards.freight import amount_text, canonical_digest, country, ensure, money
from ..money import cash, digits, formatted, require_amount

KINDS = {
    "duty": "关税|Customs duty",
    "trade": "贸易措施|Trade measure",
    "excise": "消费税|Excise",
    "levy": "附加税费|Additional levy",
    "vat": "增值或销售税|VAT or sales tax",
    "fee": "监管收费|Statutory fee",
}
BASES = {
    "customs": "完税价格|Customs value",
    "duty_paid": "完税价格及前置税费|Customs value plus earlier taxes",
    "vat": "含前置税费及境内调整|With prior taxes and VAT adjustments",
    "billed": "原发票折值|Converted invoice",
}
WEIGHTS = {
    "none": "无从量项|No specific component",
    "quantity": "成交数量|Quantity",
    "net": "净重 kg|Net kg",
    "gross": "毛重 kg|Gross kg",
    "packages": "包装件数|Packages",
    "item": "每一申报行|Per declaration item",
}
OPERATORS = {"add": "合计|Add", "max": "取大|Higher of", "min": "取小|Lower of"}
MODES = {"nearest": "四舍五入|Half up", "floor": "舍去尾数|Down", "ceil": "进位|Up"}
ROUNDS = {"nearest": ROUND_HALF_UP, "floor": ROUND_DOWN, "ceil": ROUND_UP}

FIELDS = [
    code("key", "税项代码|Tax code", 24),
    choice("kind", "类别|Type", KINDS),
    count("order", "计征顺序|Sequence", hi=999),
    count(
        "priority",
        "适用优先级|Priority",
        hi=9999,
        default=1,
        hint="数值越大越优先|Higher values take precedence",
    ),
    code("prefix", "适用税号前缀|Commodity prefix", 14, hint="通用规则填 *|Use * for all"),
    country("origin", "限定原产地|Origin", required=False),
    code("procedure", "限定程序码|Procedure", 32, False),
    code("preference", "优惠待遇码|Preference", 40, False),
    code("condition", "限定附加码|Additional code", 40, False),
    choice("base", "从价基础|Value basis", BASES, default="customs"),
    number("percent", "税率 %|Percent", lo="0", hi="100000", places=8),
    choice("weight", "从量依据|Specific basis", WEIGHTS, default="none"),
    number("specific", "从量单价|Specific charge", lo="0", places=8, default="0"),
    number("divisor", "每多少单位|Per units", lo="0.000001", places=6, default="1"),
    code("unit", "限定成交单位|Required unit", 12, False),
    choice("operator", "从价及从量|Combination", OPERATORS, default="add"),
    money("minimum", "行最低额|Minimum", lo="0", default="0"),
    money("maximum", "行最高额|Maximum", lo="0", required=False),
    choice("rounding", "舍入方式|Rounding", MODES, default="nearest"),
    number("recoverable", "可回收比例 %|Recoverable %", lo="0", hi="100", places=4, default="0"),
    text("basis", "法规、条款或核准依据|Rule reference", 300),
]


def normalize(items, ccy):
    groups = {}
    seen = set()
    rules = []
    for i, x in enumerate(items, 1):
        ensure(re.fullmatch(r"[A-Z0-9._-]+", x["key"]), "税项代码格式不符。")
        ensure(
            x["prefix"] == "*" or re.fullmatch("[0-9]{2,14}", x["prefix"]),
            "请提供数字税号前缀或通用标记。",
        )
        desc = x["kind"], x["order"]
        ensure(groups.setdefault(x["key"], desc) == desc, "同一税项的类别和计征次序必须一致。")
        if x["weight"] == "none":
            ensure(not x["specific"] and not x["unit"], "无从量项时请清空从量单价及成交单位。")
        else:
            ensure(x["specific"] > 0, "请提供从量单价。")
            ensure(
                bool(x["unit"]) == (x["weight"] == "quantity"), "仅按成交数量计征时须填写对应单位。"
            )
        if x["operator"] != "add":
            ensure(x["percent"] > 0 and x["specific"] > 0, "取大或取小须提供两种税率。")
        require_amount(x["minimum"], ccy, positive=False)
        if x["maximum"] is not None:
            require_amount(x["maximum"], ccy, positive=False)
            ensure(x["maximum"] >= x["minimum"], "上限小于最低额。")
        key = tuple(
            x[k]
            for k in ("key", "priority", "prefix", "origin", "preference", "procedure", "condition")
        )
        ensure(key not in seen, "规则重复，请核对税项和适用范围。")
        seen.add(key)
        rules.append(
            {
                "line": i,
                **{k: amount_text(v) if isinstance(v, Decimal) else v for k, v in x.items()},
            }
        )
    ensure(
        any(k == "duty" for k, n in groups.values()), "请明确关税依据，免征也须登记相应的零税率。"
    )
    ensure(len({v[1] for v in groups.values()}) == len(groups), "请为不同税项指定不同的计征次序。")
    return rules


def digest(p):
    return canonical_digest(
        p.code, p.edition, p.jurisdiction, p.flow, p.start, p.end, p.currency, p.source, p.measures
    )


def resolve(rules, item, procedure):
    candidates = defaultdict(list)
    conditions = set(re.split(r"[,，;；\s/]+", item["additional"].upper()))
    for x in rules:
        slot = candidates[x["key"]]
        if x["prefix"] != "*" and not item["code"].startswith(x["prefix"]):
            continue
        if x["origin"] and item["origin"] != x["origin"]:
            continue
        if x["procedure"] and (item["procedure"] or procedure) != x["procedure"]:
            continue
        if x["preference"] and (item["preference"] != x["preference"] or not item["origin_proof"]):
            continue
        if x["condition"] and x["condition"] not in conditions:
            continue
        slot.append(x)
    selected = []
    for key, group in candidates.items():
        ref = item["code"] + " · " + key
        ensure(group, ref + " 缺少适用规则，包括免税或不适用的明确依据。")
        highest = max(x["priority"] for x in group)
        matches = [x for x in group if x["priority"] == highest]
        ensure(len(matches) == 1, ref + " 多条规则同级匹配，请复核优先级。")
        selected.append(matches[0])
    if item["preference"]:
        ensure(any(x["preference"] for x in selected), "未匹配已申报的优惠待遇，请核查方案和证明。")
    return sorted(selected, key=lambda x: x["order"])


def assess(rule, item, values, prior, ccy):
    with localcontext() as precision:
        precision.prec = 64
        base = {
            "customs": values["customs"],
            "billed": values["billed"],
            "duty_paid": values["customs"] + prior,
            "vat": values["customs"] + prior + values["vat"],
        }[rule["base"]]
        ensure(base >= 0, "计税基础为负，请核实调整。")
        weight = rule["weight"]
        if weight == "quantity":
            ensure(rule["unit"] == item["unit"], rule["key"] + " 请核对从量税单位。")
        units = Decimal(0 if weight == "none" else 1 if weight == "item" else item[weight])
        ad = base * Decimal(rule["percent"]) / 100
        specific = units * Decimal(rule["specific"]) / Decimal(rule["divisor"])
        tax = {"add": ad + specific, "min": min(ad, specific), "max": max(ad, specific)}[
            rule["operator"]
        ]
        tax = max(tax, Decimal(rule["minimum"]))
        if rule["maximum"] is not None:
            tax = min(tax, Decimal(rule["maximum"]))
        step = Decimal(1).scaleb(-digits(ccy))
        amount = require_amount(
            tax.quantize(step, rounding=ROUNDS[rule["rounding"]]), ccy, positive=False
        )
        recoverable = cash(amount * Decimal(rule["recoverable"]) / 100, ccy)
        return dict(
            rule=rule["line"],
            key=rule["key"],
            kind=rule["kind"],
            base=formatted(base, ccy),
            units=amount_text(units),
            ad=amount_text(ad),
            specific=amount_text(specific.quantize(Decimal("0.000000000001"))),
            amount=formatted(amount, ccy),
            recoverable=formatted(recoverable, ccy),
            percent=rule["percent"],
            credit_percent=rule["recoverable"],
            basis=rule["basis"],
        )

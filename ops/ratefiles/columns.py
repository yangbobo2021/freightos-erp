# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Conservative local matches. One missing side or an unassigned column requires a decision."""

import re
import unicodedata
from decimal import Decimal

from rest_framework.exceptions import ValidationError

from ..localization import message as localized
from ..movement import Basis, Category, Direction, Mode

PRIMARY = {
    "reference": ("价目编号", "Line ID"),
    "origin": ("起运地", "Origin"),
    "destination": ("目的地", "Destination"),
    "carrier": ("承运人", "Carrier"),
    "mode": ("运输方式", "Mode"),
    "direction": ("业务方向", "Direction"),
    "category": ("货类", "Cargo type"),
    "equipment": ("装载单元", "Equipment"),
    "basis": ("计费方式", "Rate basis"),
    "currency": ("币种", "Currency"),
    "buy": ("买价", "Buy"),
    "sell": ("卖价", "Sell"),
    "minimum_buy": ("最低买价", "Minimum buy"),
    "minimum_sell": ("最低卖价", "Minimum sell"),
    "divisor": ("折重除数", "Volumetric divisor"),
    "increment": ("计费增量", "Billing increment"),
    "valid_from": ("生效日期", "Valid from"),
    "valid_until": ("有效期至", "Valid until"),
    "transit_days": ("运输天数", "Transit days"),
    "active": ("启用", "Active"),
    "notes": ("备注", "Notes"),
}
TIERS = {
    "reference": PRIMARY["reference"],
    "threshold": ("起算公斤", "From kg"),
    "buy": ("档位买价", "Buy per kg"),
    "sell": ("档位卖价", "Sell per kg"),
    "higher": ("允许进档", "Allow as-weight"),
}
BASE = frozenset(
    "origin destination carrier equipment currency buy sell valid_from valid_until transit_days".split()
)
EXTRA = {
    "reference": (
        "价目行号",
        "线路编号",
        "rate id",
        "rate ref",
        "ref",
        "line ref",
        "rate key",
        "rate number",
    ),
    "origin": (
        "起运港",
        "始发站",
        "始发港",
        "起飞机场",
        "起运机场",
        "pol",
        "aol",
        "airport of departure",
        "port of loading",
        "from",
    ),
    "destination": (
        "目的港",
        "目的站",
        "到达机场",
        "目的机场",
        "pod",
        "aod",
        "airport of destination",
        "port of discharge",
        "to",
    ),
    "carrier": ("航司", "航空公司", "船公司", "承运商", "airline", "shipping line"),
    "equipment": ("箱型", "运输单元", "unit type", "container type"),
    "currency": ("货币", "货币代码", "币别", "ccy", "curr"),
    "mode": ("运输模式", "运输类型", "transport mode", "freight mode"),
    "category": ("货物类别", "货物类型", "cargo category", "cargo class"),
    "direction": ("进出口", "流向", "trade direction"),
    "buy": (
        "采购价",
        "成本价",
        "基础买价",
        "买入价",
        "net buy",
        "buy rate",
        "purchase rate",
        "base buy",
        "cost rate",
    ),
    "sell": ("销售价", "售价", "卖出价", "基础卖价", "sell rate", "selling rate", "base sell"),
    "minimum_buy": ("买价最低收费", "最低采购价", "min buy", "buy minimum", "buy min"),
    "minimum_sell": ("卖价最低收费", "最低销售价", "min sell", "sell minimum", "sell min"),
    "basis": ("计价方式", "计价基础", "计费基础", "charge basis", "pricing basis", "billing basis"),
    "divisor": ("体积除数", "体积折重除数", "volume divisor"),
    "increment": ("进位单位", "round up", "rounding increment"),
    "valid_from": ("生效日", "有效期起", "有效起始日", "start date", "effective", "effective date"),
    "valid_until": (
        "截止日期",
        "有效期止",
        "到期日",
        "expiration",
        "expiry date",
        "end date",
        "valid to",
        "expiry",
    ),
    "transit_days": (
        "航程天数",
        "时效天数",
        "运输时间(天)",
        "transit time (days)",
        "transit (days)",
        "tt days",
    ),
    "notes": ("说明", "remarks", "comment", "comments"),
    "threshold": (
        "起算kg",
        "起算重量(kg)",
        "重量档(kg)",
        "threshold kg",
        "break kg",
        "weight break kg",
    ),
    "higher": ("进档", "是否允许进档", "as weight", "allow higher", "higher break"),
}


def compact(label):
    return re.sub(r"[\s_()./-]+", "", unicodedata.normalize("NFKC", label).casefold())


def aliases(fields):
    return {compact(name): k for k, v in fields.items() for name in (k, *v, *EXTRA.get(k, ()))}


NAMES = aliases(PRIMARY), aliases(TIERS)
DYNAMIC = {
    "buy": ("买价", "采购价", "成本价", "buy", "buy rate"),
    "sell": ("卖价", "售价", "销售价", "sell", "sell rate"),
    "higher": ("进档", "允许进档", "higher", "allow higher", "as weight"),
}
SCALE = {compact(label): k for k, vs in DYNAMIC.items() for label in vs}
THRESHOLD = re.compile(r"[0-9]{1,10}(?:\.[0-9]{1,3})?")
COLUMN = re.compile(
    r"([^\d+]+?)\s*[@+:_ ]\s*\+?(\d+(?:\.\d+)?)\s*(?:kg|公斤)?|\+?(\d+(?:\.\d+)?)\s*(?:kg|公斤)?\s*[_: ]*\s*([^\d+]+)"
)


def band(k, raw):
    if k in DYNAMIC and THRESHOLD.fullmatch(raw) and Decimal(raw) > 0:
        return k + "@" + format(Decimal(raw).normalize(), "f")
    return ""


def suggest(label, sheet):
    if mapped := NAMES[sheet].get(compact(label)):
        return mapped
    value = unicodedata.normalize("NFKC", label).strip().casefold()
    if not sheet and (match := COLUMN.fullmatch(value)):
        a, b, c, d = match.groups()
        return band(SCALE.get(compact(a or d)), b or c)
    return ""


def mapped(key, sheet):
    if isinstance(key, str):
        if key == "skip" or key in (TIERS if sheet else PRIMARY):
            return key
        if "@" in key and not sheet:
            return band(*key.split("@", 1))
    return ""


def resolve(mapping, index, dual):
    result = []
    for number, key in enumerate(mapping, 1):
        k = mapped(key, index)
        if not k:
            raise ValidationError(
                localized("请设置表 {0} 的第 {1} 列用途，或明确选择忽略。", index + 1, number)
            )
        if k != "skip" and k in result:
            raise ValidationError(
                localized("表 {0} 第 {1} 列与其他列用途重复。", index + 1, number)
            )
        result.append(k)
    needed = set(TIERS if index else BASE)
    if dual:
        needed.add("reference")
    if needed - set(result):
        raise ValidationError(localized("表 {0} 缺少必要列，请核对列对应。", index + 1))
    if not index:
        bands = {k.split("@")[1] for k in result if "@" in k}
        if bands and dual:
            raise ValidationError("请用主表档位列或单独的重量档表，不能混用。")
        if len(bands) > 40 or any(not {"buy@" + x, "sell@" + x} <= set(result) for x in bands):
            raise ValidationError("请为每档同时指定买价和卖价，最多 40 档。")
    return result


CODES = {"mode": Mode, "direction": Direction, "category": Category, "basis": Basis}
CHOICES = {key: {str(m.label).casefold(): m.value for m in fields} for key, fields in CODES.items()}
CHOICES["mode"].update(
    {"sea": "ocean", "air freight": "air", "快件": "parcel", "航空": "air", "联运": "multimodal"}
)
CHOICES["direction"].update(
    {
        "第三国业务": "cross_trade",
        "cross trade": "cross_trade",
        "cross-trade": "cross_trade",
        "国内": "domestic",
    }
)
CHOICES["basis"].update(
    {
        "毛重": "kg",
        "按公斤": "kg",
        "gross kg": "kg",
        "体积": "cbm",
        "m³": "cbm",
        "计费重量": "chargeable",
        "chargeable kg": "chargeable",
        "计费吨": "wm",
        "w/m": "wm",
        "按柜": "unit",
        "按单元": "unit",
        "per unit": "unit",
        "per job": "job",
    }
)
BOOL = {
    "是": "true",
    "否": "false",
    "启用": "true",
    "停用": "false",
    "允许": "true",
    "不允许": "false",
}


def equivalent(key, value):
    raw = value.strip()
    if key in CHOICES:
        return CHOICES[key].get(raw.casefold(), raw.casefold())
    if key in ("active", "higher") or key.startswith("higher@"):
        return BOOL.get(raw, raw.lower())
    return raw

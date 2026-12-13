# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Column names and units accepted on the original document. Never infer a unit by size."""

import re
from decimal import Decimal
from unicodedata import normalize

DIMENSIONS = ("length_cm", "width_cm", "height_cm")
MEASURES = ("weight", "net", "volume")
NUMBERS = ("packages", *MEASURES)
MAX_ROWS = 250
MASS = {"kg": "1", "g": "0.001", "lb": "0.45359237"}
LENGTH = {"cm": "1", "mm": "0.1", "m": "100", "in": "2.54", "ft": "30.48"}
SPACE = {"m3": "1", "ft3": "0.028316846592", "cm3": "0.000001"}
FACTORS = {k: Decimal(v) for k, v in {**MASS, **LENGTH, **SPACE}.items()}
UNITS = {
    "kg": ("kg", "kgs", "kilo", "kilograms", "kilogram", "公斤", "千克"),
    "g": ("g", "grams", "gram", "克"),
    "lb": ("lb", "lbs", "pound", "pounds", "磅"),
    "cm": ("cm", "厘米", "公分"),
    "mm": ("mm", "毫米"),
    "m": ("m", "米"),
    "ft": ("ft", "feet", "foot", "英尺"),
    "in": ("in", "inch", "inches", "英寸"),
    "m3": ("m3", "cbm", "cu.m.", "cubic meter", "cubic meters", "立方米", "方"),
    "cm3": ("cm3", "立方厘米"),
    "ft3": ("ft3", "cft", "cuft", "cubic feet", "立方英尺"),
}
NAMES = {
    "packages": (
        "packages",
        "package qty",
        "pkgs",
        "ctn qty",
        "qty ctns",
        "carton qty",
        "no of boxes",
        "carton count",
        "包件数",
        "包装总件数",
        "no. of cartons",
        "no of ctns",
        "no of packages",
        "no of pkgs",
        "cartons",
        "ctns",
        "boxes",
        "total packages",
        "number of packages",
        "package count",
        "总件数",
        "包装件数",
        "件数",
        "箱数",
        "包装数量",
        "件數",
        "總件數",
        "件数ctns",
        "件数pkgs",
    ),
    "goods": (
        "goods",
        "description",
        "commodity",
        "product name",
        "description of goods",
        "product",
        "品名",
        "货名",
        "货物名称",
        "货物描述",
        "产品名称",
    ),
    "country": (
        "country",
        "country of origin",
        "origin country",
        "coo",
        "原产国代码",
        "原产国",
        "原产地",
    ),
    "package_type": (
        "package type",
        "packaging",
        "packing type",
        "package unit",
        "包装单位",
        "包装类型",
        "包装方式",
        "包装",
    ),
    "unit": ("unit", "unit no", "单元序号"),
    "sku": ("sku", "item no", "货号", "物料号"),
    "lot": ("lot", "lot no", "批次"),
    "marks": ("marks", "shipping marks", "唛头"),
    "serial": ("serial", "serial no", "序列号"),
    "category": ("category", "货类代码"),
    "temp_min": ("temp min", "min temp c", "温度下限"),
    "temp_max": ("temp max", "max temp c", "温度上限"),
}
QUANTITIES = {
    "weight": (
        "gross weight",
        "gross wt",
        "gross",
        "g.w.",
        "gr.wt.",
        "毛重",
        "weight",
        "gross mass",
        "毛重量",
    ),
    "net": ("net weight", "net wt", "net", "n.w.", "净重", "净重量", "net mass"),
    "volume": ("volume", "measurement", "体积", "方数", "體積", "meas.", "cubic volume"),
    "length_cm": ("length", "l", "长", "长度"),
    "width_cm": ("width", "w", "宽", "宽度"),
    "height_cm": ("height", "h", "高", "高度"),
}
PER = (
    "per carton",
    "per box",
    "per pkg",
    "per package",
    "per piece",
    "/carton",
    "/ctn",
    "/pkg",
    "/box",
    "/piece",
    "/pc",
    "per ctn",
    "each",
    "每件",
    "每箱",
    "单件",
    "单箱",
)
TOTAL = (
    "total",
    "grand total",
    "shipment total",
    "total quantity",
    "总合",
    "总和",
    "总计数量",
    "合计",
    "总计",
    "总合计",
    "总数",
    "總計",
    "合計",
    "totals",
)
SUBTOTAL = ("subtotal", "page total", "subtotal amount", "页小计", "小計", "小计", "本页合计")


def compact(text):
    return re.sub(r"[\s._()\[\]:：\-^]+", "", normalize("NFKC", str(text)).strip().casefold())


BASE = {compact(x): key for key, names in NAMES.items() for x in names}
MEASURE = {compact(x): key for key, names in QUANTITIES.items() for x in names}
UNIT = {compact(x): code for code, items in UNITS.items() for x in items}
PER_MARKS = tuple(map(compact, PER))
TOTALS = set(map(compact, TOTAL))
SUBTOTALS = set(map(compact, SUBTOTAL))


def allowed(key, unit):
    return unit in (LENGTH if key in DIMENSIONS else SPACE if key == "volume" else MASS)


def heading(value):
    raw = compact(value)
    if not raw:
        return
    if key := BASE.get(raw):
        return dict(key=key, unit="", each=False)
    each = False
    for marker in PER_MARKS:
        if marker in raw:
            raw = raw.replace(marker, "")
            each = True
            break
    if not each:
        raw = raw.removeprefix("total").removeprefix("总")
    if UNIT.get(raw) in SPACE:
        return dict(key="volume", unit=UNIT[raw], each=each)
    for name, key in MEASURE.items():
        if not raw.startswith(name):
            continue
        suffix = raw[len(name) :]
        unit = UNIT.get(suffix.removeprefix("/"))
        if not suffix or (unit and allowed(key, unit)):
            return dict(key=key, unit=unit or "", each=each or key in DIMENSIONS)
    for name, key in MEASURE.items():
        if (
            len(name) >= 2
            and raw.startswith(name)
            and any(c.isalpha() or c in "/?" for c in raw[len(name) :])
        ):
            return dict(key=key, unit="?", each=each or key in DIMENSIONS)
    return None


def columns(row):
    result = []
    for i, value in enumerate(row):
        if col := heading(value):
            result.append(dict(**col, index=i, title=str(value).strip()[:120]))
    keys = {c["key"] for c in result}
    if "packages" in keys and keys.intersection((*MEASURES, *DIMENSIONS)):
        return result
    return []

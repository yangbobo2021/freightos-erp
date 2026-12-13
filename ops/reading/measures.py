# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read shipment totals conservatively. Price bands and per-piece figures are not totals."""

import re
from decimal import ROUND_HALF_UP, Decimal

from ..loadsheet.headings import FACTORS, MASS, SPACE, UNITS, compact

PACKAGE = r"ctns?|pkgs?|cartons?|boxes|packages?|pcs?|pieces?|件|箱|包"
EXTRA = {
    "t": ("t", "mt", "tonne", "tonnes", "metric ton", "metric tons", "吨", "公吨"),
    "m3": ("立方", "cubic metre", "cubic metres", "m^3"),
}
ALIASES = {
    u: key for key in (*MASS, *SPACE, "t") for u in (*UNITS.get(key, ()), *EXTRA.get(key, ()))
}
CANONICAL = {compact(u): key for u, key in ALIASES.items()}
SCALE = {**FACTORS, "t": Decimal("1000")}
FORM = "|".join(re.escape(u) for u in sorted(ALIASES, key=len, reverse=True))
UNIT = rf"(?:{FORM}|{PACKAGE})(?![A-Za-z0-9])"
AMOUNT = re.compile(r"(?<![0-9._])(?:[0-9]+(?:[.,][0-9]+)*|\.[0-9]+)")
DECIMAL = re.compile(r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,10})(?:\.[0-9]{1,3})?|\.[0-9]{1,3}")
SUFFIX = re.compile(rf"\s*({UNIT})", re.I)
PACK = r"(?:number\s+of\s+|total\s+)?(?:no\.?\s*of\s+)?(?:packages?|pkgs?|cartons?|ctns?|pieces?|pcs?|boxes)|(?:总)?件数|包装数量|总箱数|箱数"
GROSS = r"(?:total\s+)?(?:gross(?:\s*(?:weight|wt\.?))?|g[./]?w\.?)|(?:总)?毛重(?:量)?"
VOLUME = r"(?:total\s+)?(?:volume|measurement|cbm)|(?:总)?体积|方数"
LABEL = re.compile(
    rf"(?<![A-Za-z])(?:(?P<packages>{PACK})|(?P<weight>{GROSS})|(?P<volume>{VOLUME}))"
    rf"(?![A-Za-z])\s*(?:[\[(]\s*(?P<unit>{UNIT})\s*[\])])?"
    r"\s*(?:[:=]|为|是|约为|改为|调整为|is)?\s*$",
    re.I,
)
NOT_TOTAL = re.compile(
    r"(?:n[./]?w\.?|c[./]?w\.?|net(?:t)?|chg|chargeable|charged|billable|billed|billing|"
    r"volumetric|dim(?:ensional)?|volume|dim\s*wt|minimum|min\.?|max(?:imum)?|"
    r"rate(?:\s+break)?|tariff|price|break|allowance|limit|per\s+\w+|each|单(?:件|箱|个|票)|"
    r"每(?:件|箱|个|票|包)|净重?|计费重?|收费重?|材积重?|体积重?|泡重|运价|起步|最低|不足|不低于|最多|"
    r"上限|限重|不少于|至少|最少|以下|约|大约|预计|about|approx\.?|under|over|up to|from|less than|more than)"
    r"(?:\s*(?:weight|wt\.?|重量|体积|毛重|总重|总计|总量|合计))?\s*[:=]?\s*$",
    re.I,
)
PER_OR_OTHER = re.compile(
    r"^\s*(?:(?:/\s*|per\s+)(?:pkg|ctn|carton|pc|piece|unit|pallet|box|bag|件|个|箱|包|票)|"
    r"each\b|ea\b|apiece\b|net\b|n[./]?w\b|chargeable\b|billable\b|volumetric\b|"
    r"净重|计费|每(?:件|箱|个|包|票)|起(?:步|计)?[，。;,]|以内|以下|以上|左右|不等|到\s*\d|至\s*\d|"
    r"[-~–—〜～+]\s*\d|to\s+\d|or\s+\d|[±%])",
    re.I,
)
MULTIPLIER = re.compile(r"^\s*[*×xX]\s*\d")
RANGE = re.compile(r"(?:[-–—+~≈><≥≤@*×±]|[0-9]\s*(?:to|or|x|至|到|/))\s*$", re.I)
FOLLOW = re.compile(
    r"^\s*(?:$|[|;,.。/\])]|件数|毛重|体积|品名|货名|货好|总计|[0-9]+\s*x|GW\b|CBM\b|Gross\b|Volume\b)",
    re.I,
)
FREE = re.compile(
    r"(?:^|[;|/,。]|共|合计|总计|共计|总重|总重[:=]|重量[:=]?|weight\s*[:=]?|total|合共|空运|海运|进口|出口|普货|(?:20|40|45)(?:GP|DC|HQ|HC|RF)|[0-9]\s*(?:ctns?|cartons?|件|箱|pcs?|pkgs?|kgs?|cbm|m3|公斤|方))\s*$",
    re.I,
)


def unit_key(value):
    if not value:
        return ""
    return CANONICAL.get(compact(value), "package")


def convert(raw, key, unit):
    if len(raw) > 18 or not DECIMAL.fullmatch(raw):
        return
    number = Decimal(raw.replace(",", ""))
    if number <= 0:
        return
    if key == "packages":
        if number % 1 or unit not in ("", "package"):
            return
        return str(int(number))
    if not unit:
        unit = "kg" if key == "weight" else "m3"
    if unit not in ((*MASS, "t") if key == "weight" else SPACE):
        return
    if SCALE[unit] == 1:
        return format(number, "f")
    value = (number * SCALE[unit]).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    if value > 0:
        return format(value.normalize(), "f")


def read(line):
    for m in AMOUNT.finditer(line.text):
        a, b = m.span()
        prefix = line.text[max(0, a - 96) : a]
        if b - a > 18 or RANGE.search(prefix):
            continue
        label = LABEL.search(prefix)
        suffix = SUFFIX.match(line.text, b)
        if not label and not suffix:
            continue
        preceding = prefix[: label.start()] if label else prefix
        if NOT_TOTAL.search(preceding):
            continue
        end = suffix.end() if suffix else b
        rest = line.text[end : end + 48]
        if PER_OR_OTHER.match(rest) or (not suffix and not FOLLOW.match(rest)):
            continue
        explicit = label["unit"] if label else None
        token = suffix[1] if suffix else explicit
        unit = unit_key(token)
        if explicit and unit != unit_key(explicit):
            continue
        if label:
            key = next(k for k in ("packages", "weight", "volume") if label[k])
            start = a - len(prefix) + label.start()
        else:
            if preceding and preceding[-1].isascii() and preceding[-1].isalpha():
                continue
            key = "packages" if unit == "package" else "volume" if unit in SPACE else "weight"
            if key == "weight" and not FREE.search(prefix):
                continue
            start = a
        if key != "packages" and MULTIPLIER.match(rest):
            continue
        if value := convert(m[0], key, unit):
            details = {"amount": line.raw[a:b]}
            if token:
                details["unit"] = token
            elif key in ("weight", "volume"):
                details["assumed"] = "kg" if key == "weight" else "m³"
            line.emit(key, value, start, end, **details)

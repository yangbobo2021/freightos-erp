# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Operational intent with explicit alternatives and scoped negatives."""

import re

from ..movement import EQUIPMENT

RULES = {
    "mode": {
        "air": r"空运|航空货运|(?<![A-Za-z])(?:air\s*(?:freight|cargo|shipment|express|export|import|rfq)|(?:h|m)?awb)(?![A-Za-z])|(?<![A-Za-z])air(?=\s*(?:[|;:/-]|$))",
        "ocean": r"(?<!上)海运(?!输公司)|(?<![A-Za-z])(?:ocean|sea(?:\s+freight)?)(?![A-Za-z])",
        "road": r"公路|卡车|\b(?:ftl|ltl|trucking|truckload|road freight|road transport)\b",
        "rail": r"铁路|班列|\brail(?:way)? (?:freight|cargo|transport|shipment)\b",
        "river": r"内河|驳船|\b(?:barge|inland waterway)\b",
        "multimodal": r"多式联运|海空联运|空海联运|海铁联运|\b(?:multi[- ]?modal|intermodal)\b",
        "parcel": r"快递|包裹|\b(?:parcel|courier)\b",
    },
    "direction": {
        "export": r"出口|\bexport\b",
        "import": r"进口|\bimport\b",
        "domestic": r"(?:国内|境内)(?:运输|货运|配送)|\bdomestic\b",
        "transit": r"过境|\btransit (?:cargo|shipment|trade)\b",
        "cross_trade": r"第三国(?:贸易|运输)?|三国贸易|\bcross[- ]?trade\b",
    },
    "category": {
        "cold": r"温控|冷链|恒温|\b(?:temperature[- ]controlled|cold[- ]chain)\b",
        "electronics": r"电子产品|\belectronics\b",
        "hazardous": r"危险品|危险货物|\b(?:dangerous goods|hazardous (?:goods|cargo|material[s]?)|hazmat)\b",
        "general": r"普货|普通货物|\bgeneral cargo\b",
        "project": r"大件工程|工程大件|超限|\b(?:oversi[sz]ed|project cargo|out of gauge)\b",
        "fresh": r"鲜活易腐|易腐品|\bperishables?\b",
        "medical": r"医药|药品|\bpharma(?:ceuticals?)?\b",
        "valuable": r"贵重(?:品|货物)?|\b(?:valuables|valuable cargo)\b",
        "fragile": r"易碎(?:品)?|\bfragile\b",
        "liquid": r"液体|\bliquids?\b",
        "bulk": r"散货|\b(?:dry |liquid )?bulk cargo\b",
        "vehicle": r"整车商品|商品车|车辆|\b(?:vehicles|automobiles)\b",
        "live": r"活体(?:动物)?|\blive animals?\b",
        "food": r"食品|\b(?:foodstuffs?|food products)\b",
        "fashion": r"服饰|服装|\b(?:fashion|apparel|garments)\b",
        "bonded": r"保税(?:货物)?|\bbonded (?:cargo|goods)\b",
        "mail": r"邮政邮件|邮政包裹|\bpostal mail\b",
        "household": r"个人物品|私人物品|\b(?:household goods|personal effects)\b",
        "special": r"其他特殊货物|\bother special cargo\b",
    },
}
ALTERNATIVE = re.compile(r"或|比较|选择|备选|改为|\b(?:or|vs|versus|alternative|instead)\b", re.I)
PROFILES = {
    key: re.compile("|".join(f"(?P<{name}>{pattern})" for name, pattern in rules.items()), re.I)
    for key, rules in RULES.items()
}
NEGATIVE = re.compile(
    r"(?:(?:\bnon|\bno|\bnot|\bwithout|\bexcept|\bexclude|\bexcluding|\bavoid)"
    r"(?:[- ]?(?:a|an|for|any|use|using|by|via|required|shipping))?|"
    r"并非|非|不属于|不含|不用|不走|不是|不做|不需要|无需|无须|没有|不|取消|禁止)"
    r"[\s\-:]*$",
    re.I,
)
NEGATIVE_AFTER = re.compile(
    r"^\s*(?:不需要|取消|无需|除外|(?:is\s+)?not\s+(?:required|needed|allowed|applicable)\b|excluded\b|[:=]\s*(?:none\b|no\b|否|无))",
    re.I,
)
CODE = re.compile(
    r"(?<![A-Za-z0-9])(?:EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)(?![A-Za-z0-9])", re.I
)
OTHER = "|".join(k for k, v in EQUIPMENT if not k[0].isdigit())
UNIT = re.compile(
    rf"(?<![A-Za-z0-9.])(?<![0-9],)([0-9]{{1,3}})\s*(?:[X×*]|个|台)\s*(?:(20|40|45)\s*['’′]?\s*(GP|HC|HQ|RF|DC|OT|FR|TK)|({OTHER}))(?![A-Za-z0-9])",
    re.I,
)
EQUIPMENT_SET = {k for k, v in EQUIPMENT}
ROUTE_CONTEXT = re.compile(
    r"(?:airport|origin|destination|from|to|via|机场|起点|目的地|[→/–—-])\s*:?\s*$", re.I
)


def negated(text, match):
    a, b = match.span()
    return NEGATIVE.search(text[max(0, a - 36) : a]) or NEGATIVE_AFTER.match(text[b : b + 32])


def read(line):
    for key, profile in PROFILES.items():
        for match in profile.finditer(line.text):
            if negated(line.text, match):
                continue
            # SEA is also an airport. Never infer ocean mode from a bare stop in a route.
            if match[0].lower() == "sea" and (
                ROUTE_CONTEXT.search(line.text[max(0, match.start() - 30) : match.start()])
                or re.match(r"\s*(?:[→/–—-]|to\b)", line.text[match.end() : match.end() + 25], re.I)
            ):
                continue
            line.emit(key, match.lastgroup, *match.span())
    for match in UNIT.finditer(line.text):
        if negated(line.text, match) or not int(match[1]):
            continue
        if match[4]:
            code = match[4].upper()
        else:
            suffix = match[3].upper()
            code = match[2] + {"HC": "HQ", "DC": "GP"}.get(suffix, suffix)
        if code in EQUIPMENT_SET:
            line.emit("equipment", code, *match.span())
            line.emit("quantity", match[1], *match.span())
    for match in CODE.finditer(line.text):
        prefix = line.text[max(0, match.start() - 35) : match.start()]
        if negated(line.text, match) or ROUTE_CONTEXT.search(prefix):
            continue
        if re.match(r"\s*(?:[→–—-]|to\b)", line.text[match.end() : match.end() + 25], re.I):
            continue
        line.emit("incoterm", match[0], *match.span())

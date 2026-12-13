# SPDX-FileCopyrightText: 2026 yangbobo2021
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from rest_framework.exceptions import ValidationError

from .airports import airport_code
from .checks import FIELDS, NUMERIC
from .movement import EQUIPMENT, Category, Direction, Mode
from .ports import PORTS

DUE = re.compile(
    r"(?:最迟|不晚于|到达期限|最晚(?:到达)?|最迟到达|交付日|到货期限|arriv(?:e|al) by|deliver(?:y)? by|due|deadline)\s*[:：]?\s*(20\d\d-\d{2}-\d{2})",
    re.I,
)
MAIL_KEYS = (
    "mode",
    "direction",
    "category",
    "origin",
    "destination",
    "equipment",
    "quantity",
    "goods",
    "ready_on",
    "deliver_by",
    "incoterm",
    "shipper",
    "consignee",
    "packages",
    "volume",
    "weight",
    "hbl",
)
LABELS = {
    "packages": r"(?:number of |total )?(?:no\.? of )?(?:packages?|pkgs?|cartons?|ctns?|件数|总件数|包装数量)",
    "weight": r"gross\s*(?:weight|wt\.?)|g\.?w\.?|毛重",
    "volume": r"volume|measurement|cbm|体积|方数",
    "shipper": r"shipper|发货人|托运人",
    "consignee": r"consignee|收货人",
    "goods": r"commodity|description of goods|goods|货物名称|品名|货名",
    "hbl": r"h/?b/?l(?: no\.?)?|分提单号|分单号",
    "incoterm": r"incoterms?|贸易条款|成交方式",
}
PORT_NAMES = {
    name.lower(): code for code, item in PORTS.items() for name in (item["zh"], item["en"], code)
}
PORT_PATTERN = re.compile(
    "|".join(
        re.escape(name)
        if not name.isascii()
        else r"(?<![A-Za-z])" + re.escape(name) + r"(?![A-Za-z])"
        for name in sorted(PORT_NAMES, key=len, reverse=True)
    ),
    re.I,
)


def normalize_fields(raw, allowed):
    if not isinstance(raw, dict):
        raise ValidationError("提取结果必须是字段对象。")
    result = {}
    for key in allowed:
        value = raw.get(key)
        if value is None or value == "":
            continue
        if not isinstance(value, (str, int, float)) or len(str(value)) > 220:
            raise ValidationError({key: "请核对字段内容。"})
        text = str(value).strip()
        if not text:
            continue
        if key in NUMERIC or key == "quantity":
            if not re.fullmatch(r"(?:\d{1,3}(?:,\d{3})+|\d{1,10})(?:\.\d{1,3})?", text):
                raise ValidationError({key: "请输入数值，最多三位小数。"})
            number = Decimal(text.replace(",", ""))
            if key in ("packages", "quantity") and (number % 1 or number <= 0):
                raise ValidationError({key: "请输入正整数。"})
            limit = {"packages": 2147483647, "quantity": 999, "volume": 99999999}.get(
                key, 9999999999
            )
            if number > limit:
                raise ValidationError({key: "数值超出范围。"})
            text = str(int(number)) if key in ("packages", "quantity") else format(number, "f")
        if key in ("shipper", "consignee", "goods", "hbl"):
            if len(text) > {"hbl": 48, "goods": 200}.get(key, 180):
                raise ValidationError({key: "内容过长，请核实。"})
        if key in ("mode", "direction", "category"):
            text = text.lower()
            if text not in {"mode": Mode, "direction": Direction, "category": Category}[key].values:
                raise ValidationError({key: "请核实运输方式、方向或货类。"})
        if key == "equipment":
            text = text.upper()
            if text not in dict(EQUIPMENT):
                raise ValidationError({key: "请核实箱型。"})
        if key == "incoterm":
            text = text.upper()
            if text not in "EXW FCA FAS FOB CFR CIF CPT CIP DAP DPU DDP".split():
                raise ValidationError({key: "请核实贸易条款。"})
        if key in ("origin", "destination"):
            text = text.upper()
            if raw.get("mode") == "air" and len(text) == 3:
                text = airport_code(text)
            if not re.fullmatch("[A-Z]{2}[A-Z2-9]{3}", text):
                raise ValidationError({key: "请使用五位港口代码。"})
        if key in ("ready_on", "deliver_by"):
            try:
                text = date.fromisoformat(text).isoformat()
            except ValueError as error:
                raise ValidationError({key: "日期格式应为 YYYY-MM-DD。"}) from error
        result[key] = text
    return result


def extract(text, keys=FIELDS):
    raw = {}
    for key, pattern in LABELS.items():
        match = re.search(
            r"(?:^|[\s|,，;；])(?:"
            + pattern
            + r")\s*(?:\((?:kgs?|cbm)\))?[\t :：=\-]+([^\n|;；，]+)",
            text,
            re.I,
        )
        if not match:
            continue
        value = match[1].strip()[:180]
        if key in NUMERIC:
            amount = re.match(r"([\d,.]+)\s*([a-z³\u4e00-\u9fa5]*)", value, re.I)
            if not amount:
                continue
            unit = amount[2].lower()
            if key == "weight" and unit and unit not in ("kg", "kgs", "公斤", "千克"):
                continue
            if key == "volume" and unit and unit not in ("m³", "cbm", "立方米", "方", "m"):
                continue
            value = amount[1]
        raw[key] = value
    if "packages" not in raw and (
        match := re.search(r"([\d,]+)\s*(?:ctns?|pkgs?|cartons?|件)\b", text, re.I)
    ):
        raw["packages"] = match[1]
    if "volume" not in raw and (match := re.search(r"([\d.]+)\s*(?:cbm|m³|立方米)", text, re.I)):
        raw["volume"] = match[1]
    profiles(text, raw)
    hits = []
    for match in PORT_PATTERN.finditer(text):
        code = PORT_NAMES[match[0].lower()]
        if code not in hits:
            hits.append(code)
        prefix = text[max(0, match.start() - 25) : match.start()]
        if re.search(r"(?:POL|起运港|装货港|port of loading)\s*[:：]?\s*$", prefix, re.I):
            raw["origin"] = code
        if re.search(r"(?:POD|目的港|卸货港|port of discharge)\s*[:：]?\s*$", prefix, re.I):
            raw["destination"] = code
    if len(hits) == 2 and "origin" not in raw and "destination" not in raw:
        raw.update(origin=hits[0], destination=hits[1])
    if raw.get("mode") == "air":
        pair = re.search(
            r"(?<![A-Za-z])([A-Z]{3})\s*(?:→|->|[-/–—]|至|到|\bto\b)\s*([A-Z]{3})(?![A-Za-z])",
            text,
            re.I,
        )
        if pair:
            a, b = [airport_code(code.upper()) for code in pair.groups()]
            if len(a) == 5 and len(b) == 5:
                raw.update(origin=a, destination=b)
    equipment = re.search(
        r"(?<!\d)(\d{1,3})\s*(?:[X×*]|个|台)\s*(20|40|45)\s*['’]?\s*(GP|HC|HQ|RF|DC)", text, re.I
    )
    if equipment:
        suffix = equipment[3].upper()
        raw.update(
            quantity=equipment[1],
            equipment=equipment[2] + {"HC": "HQ", "DC": "GP"}.get(suffix, suffix),
        )
    if match := re.search(r"\b(EXW|FCA|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP|FAS)\b", text, re.I):
        raw["incoterm"] = match[1].upper()
    if match := re.search(
        r"(?:货好(?:日期|时间)?|ready(?:\s+on|\s+date)?)\s*[:：]?\s*(20\d\d)[-年/.](\d{1,2})[-月/.](\d{1,2})",
        text,
        re.I,
    ):
        raw["ready_on"] = f"{match[1]}-{int(match[2]):02d}-{int(match[3]):02d}"
    due = set(DUE.findall(text))
    if len(due) == 1:
        raw["deliver_by"] = due.pop()
    fields = {}
    for key in keys:
        try:
            fields.update(normalize_fields(raw, [key]))
        except (ValidationError, InvalidOperation):
            continue
    return fields


def profiles(text, raw):
    rules = {
        "mode": {
            "ocean": r"海运|\bocean|\bsea freight",
            "air": r"空运|航空货运|\bair\s*(?:freight|cargo|shipment)|\b(?:MAWB|HAWB)\b",
            "road": r"公路|卡车|\b(?:ftl|ltl|trucking|road freight)\b",
            "rail": r"铁路|班列|\brail freight",
            "river": r"内河|驳船|\bbarge\b",
            "multimodal": r"多式联运|海空联运|\b(?:multimodal|intermodal)\b",
            "parcel": r"快递|包裹|\b(?:parcel|courier)\b",
        },
        "direction": {
            "import": r"进口|\bimport\b",
            "export": r"出口|\bexport\b",
            "domestic": r"境内运输|国内运输|\bdomestic\b",
            "cross_trade": r"第三国|\bcross[- ]trade\b",
            "transit": r"过境|\btransit cargo\b",
        },
        "category": {
            "cold": r"温控|冷链|\bcold chain\b",
            "electronics": r"电子产品|\belectronics\b",
            "medical": r"医药|\bpharma\b",
            "project": r"大件工程|超限|\boversized\b",
            "hazardous": r"危险品|\bdangerous goods\b",
            "general": r"普货|\bgeneral cargo\b",
        },
    }
    for key, mappings in rules.items():
        matches = [code for code, pattern in mappings.items() if re.search(pattern, text, re.I)]
        if len(matches) == 1:
            raw[key] = matches[0]
    item = re.search(
        r"(?<!\d)(\d{1,3})\s*(?:[X×*]|个|台)\s*(ULD|PALLET|PIECE|LOOSE|LTL|FTL|WAGON|BAG|LCL|BULK)(?![A-Za-z])",
        text,
        re.I,
    )
    if item:
        raw.update(quantity=item[1], equipment=item[2].upper())
    if "weight" not in raw and (
        match := re.search(r"(?<![\d.])([\d,.]+)\s*(?:kgs?\b|公斤|千克)", text, re.I)
    ):
        raw["weight"] = match[1]

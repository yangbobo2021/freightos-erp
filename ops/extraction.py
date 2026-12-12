# SPDX-FileCopyrightText: 2026 yangbobo2021
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from rest_framework.exceptions import ValidationError

from .checks import FIELDS, NUMERIC
from .models import EQUIPMENT
from .ports import PORTS

MAIL_KEYS = (
    "origin",
    "destination",
    "equipment",
    "quantity",
    "goods",
    "ready_on",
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
            if not re.fullmatch("[A-Z]{2}[A-Z2-9]{3}", text):
                raise ValidationError({key: "请使用五位港口代码。"})
        if key == "ready_on":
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
    fields = {}
    for key in keys:
        try:
            fields.update(normalize_fields(raw, [key]))
        except (ValidationError, InvalidOperation):
            continue
    return fields

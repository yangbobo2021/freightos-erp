# SPDX-FileCopyrightText: 2026 yangbobo2021
import re
from datetime import date
from decimal import Decimal

from rest_framework.exceptions import ValidationError

from .airports import airport_code
from .checks import FIELDS, NUMERIC
from .movement import EQUIPMENT, Category, Direction, Mode
from .parsing import Evidence, grid, labels, measures, profile, routes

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
            if len(text.split(".")[0].replace(",", "")) > 10:
                raise ValidationError({key: "数值超出范围。"})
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


def read_parts(parts, keys=MAIL_KEYS, *, mode_hint=""):
    """Share only an unambiguous transport mode across a subject and body."""
    keys = tuple(keys)
    allowed = tuple(dict.fromkeys((*keys, "mode")))
    sources = []
    modes = set()
    mixed = False
    for text in parts:
        evidence = Evidence(normalize_fields, allowed)
        lines = []
        raw_lines = text.splitlines()
        blocks = grid.scan(raw_lines)
        skip = {n: block for block in blocks for n in range(block.first, block.last + 1)}
        for number, raw in enumerate(raw_lines, 1):
            if block := skip.get(number):
                if block.last == number:
                    for key, value in block.totals.items():
                        evidence.line(number, raw).emit(
                            key, value, 0, len(raw), table_first=block.first
                        )
                continue
            if not raw.strip():
                continue
            line = labels.read(evidence.line(number, raw))
            profile.read(line)
            measures.read(line)
            lines.append(line)
        local_modes = {row["value"] for row in evidence.options.get("mode", [])}
        modes.update(local_modes)
        mixed = mixed or (len(local_modes) > 1 and bool(profile.ALTERNATIVE.search(text)))
        sources.append((evidence, lines))
    if "multimodal" in modes and not mixed:
        modes = {"multimodal"}
        for evidence, _ in sources:
            entries = [
                row for row in evidence.options.get("mode", []) if row["value"] == "multimodal"
            ]
            if entries:
                evidence.options["mode"] = entries
            else:
                evidence.options.pop("mode", None)
    if len(modes) <= 1:
        mode = next(iter(modes), mode_hint)
        for _, lines in sources:
            for line in lines:
                routes.read(line, mode == "air")
    return [
        {key: rows for key, rows in evidence.ordered().items() if key in keys}
        for evidence, _ in sources
    ]


def observations(text, keys=MAIL_KEYS, *, mode_hint=""):
    return read_parts([text], keys, mode_hint=mode_hint)[0]


def extract(text, keys=FIELDS):
    return {
        key: rows[0]["value"] for key, rows in observations(text, keys).items() if len(rows) == 1
    }

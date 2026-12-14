# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read a bounded workbook without calculating formulas or losing the source coordinates."""

import csv
import hashlib
import io
import json
from dataclasses import dataclass
from datetime import datetime

from rest_framework.exceptions import ValidationError

from ..files import open_sheet
from ..localization import message as localized
from ..tables import workbook
from .columns import BASE, CODES, PRIMARY, TIERS, equivalent, resolve, suggest

SINGLE = "origin destination carrier equipment currency buy sell valid_from valid_until transit_days notes active mode direction category basis divisor increment minimum_buy minimum_sell".split()
MAX_HEADER = 20
BATCH = (1000, 5000)
WIDTH = (144, 16)


def template(en, flavor):
    if flavor not in ("", "breaks"):
        raise ValidationError("请选择普通运价表或含重量档的双表。")
    required = BASE | {"reference"} if flavor else BASE
    filters = {key: cls.values for key, cls in CODES.items()}
    tabs = [
        ("rates", {k: PRIMARY[k][0] for k in (PRIMARY if flavor else SINGLE)}, required, filters)
    ]
    if flavor:
        tabs.append(
            ("breaks", {k: v[0] for k, v in TIERS.items()}, TIERS, {"higher": ("true", "false")})
        )
    return workbook("rates-breaks" if flavor else "rates", en, tabs)


def option(data, key, default):
    raw = data.get(key)
    if raw is None:
        return default
    if not isinstance(raw, str) or len(raw) > 24000:
        raise ValidationError("无法读取运价导入选项，请重新选择。")
    try:
        parsed = json.loads(raw)
        if parsed is None:
            raise ValueError
        return parsed
    except (ValueError, RecursionError) as e:
        raise ValidationError("无法读取运价导入选项，请重新选择。") from e


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def text(raw):
    if isinstance(raw, datetime):
        return raw.date().isoformat()
    return str(raw).strip() if raw is not None else ""


def values(rows, index, excel):
    result = []
    size = 0
    for n, row in enumerate(rows, 1):
        if n > BATCH[index] + MAX_HEADER or len(row) > WIDTH[index]:
            raise ValidationError(
                localized(
                    "表 {0} 最多 {1} 行数据、{2} 列，请清除表外单元格。",
                    index + 1,
                    BATCH[index],
                    WIDTH[index],
                )
            )
        if excel and any(c.data_type in ("f", "e") for c in row):
            raise ValidationError(
                localized("表 {0} 第 {1} 行含公式或错误，请粘贴为值并核对。", index + 1, n)
            )
        cells = [text(c.value if excel else c) for c in row]
        while cells and not cells[-1]:
            cells.pop()
        size += sum(map(len, cells))
        if size > 4000000 or any(len(c) > 4096 or "\0" in c for c in cells):
            raise ValidationError(
                localized("表 {0} 的内容过长或含无效字符，请拆分并检查。", index + 1)
            )
        result.append(cells)
    if not result or not any(result):
        raise ValidationError(localized("表 {0} 为空，请核实文件和表头。", index + 1))
    return result


def read(filename, data):
    try:
        if filename.casefold().endswith(".csv"):
            try:
                raw = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                raw = data.decode("gb18030")
            reader = csv.reader(io.StringIO(raw, newline=""), strict=True)
            return [("rates", values(reader, 0, False))]
        if not filename.casefold().endswith(".xlsx"):
            raise ValidationError("请上传运价 CSV 或 XLSX 文件。")
        book = open_sheet(data, data_only=False)
        try:
            if len(book.worksheets) not in (1, 2) or len(book.sheetnames) != len(book.worksheets):
                raise ValidationError("请保留一张运价主表，可在第二张表列出重量档。")
            result = []
            for i, sheet in enumerate(book.worksheets):
                sheet.reset_dimensions()
                result.append((sheet.title, values(sheet.iter_rows(), i, True)))
            return result
        finally:
            book.close()
    except ValidationError:
        raise
    except Exception as e:
        raise ValidationError("无法解析表格，请检查格式和编码。") from e


def match_header(rows, index):
    def score(n):
        matches = {suggest(c, index) for c in rows[n - 1] if 0 < len(c) <= 160}
        return len(matches - {""}), bool(rows[n - 1])

    return max(range(1, min(MAX_HEADER, len(rows)) + 1), key=score)


@dataclass
class Sheet:
    index: int
    name: str
    header: int
    rows: list

    def __post_init__(self):
        h = self.header
        if type(h) is not int or not 1 <= h <= min(MAX_HEADER, len(self.rows)):
            raise ValidationError(localized("请从表 {0} 前 20 行选择有效表头。", self.index + 1))
        first = self.rows[h - 1]
        if any(len(k) > 160 for k in first):
            raise ValidationError("请缩短过长的表头或改选表头行。")
        width = max(map(len, self.rows[h - 1 :]))
        self.titles = first + [""] * (width - len(first))
        self.data = [(n, r) for n, r in enumerate(self.rows[h:], h + 1) if r]
        self.fields = [suggest(k, self.index) for k in self.titles]

    def base(self):
        return dict(name=self.name, header=self.header, titles=self.titles)

    def layout(self):
        return {**self.base(), "fields": self.fields}

    def inspect(self, dual):
        schema = TIERS if self.index else PRIMARY
        required = TIERS if self.index else BASE | {"reference"} if dual else BASE
        choices = [
            dict(key=k, zh=zh, en=en, required=k in required) for k, (zh, en) in schema.items()
        ]
        sample = [""] * len(self.fields)
        for _, row in self.data:
            for j, cell in enumerate(row):
                if cell and not sample[j]:
                    sample[j] = cell[:100]
        return dict(
            **self.layout(),
            size=len(self.data),
            samples=sample,
            choices=choices,
            candidates=[
                dict(row=n, label=" · ".join(v[:50] for v in row[:8] if v)[:160])
                for n, row in enumerate(self.rows[:MAX_HEADER], 1)
            ],
        )

    def apply(self, fields, dual):
        if not isinstance(fields, list) or len(fields) != len(self.titles):
            raise ValidationError("价表列数与对应关系不符，请重新核对。")
        if (self.index == 0 and not self.data) or not self.titles:
            raise ValidationError("没有可导入的记录。")
        if len(self.data) > BATCH[self.index]:
            raise ValidationError(
                localized(
                    "表 {0} 最多 {1} 行数据、{2} 列，请清除表外单元格。",
                    self.index + 1,
                    BATCH[self.index],
                    WIDTH[self.index],
                )
            )
        self.fields = resolve(fields, self.index, dual)

    def entries(self):
        for n, cells in self.data:
            yield (
                n,
                {
                    key: equivalent(key, value)
                    for key, value in zip(self.fields, cells, strict=False)
                    if key != "skip" and value
                },
            )


def parse(request, filename, blob, *, inspect=False):
    tabs = read(filename, blob)
    raw = option(request.data, "headers" if inspect else "layout", None)
    if raw is not None and (not isinstance(raw, list) or len(raw) != len(tabs)):
        raise ValidationError("工作表数量已变化，请重新核对。")
    sheets = []
    for i, (name, rows) in enumerate(tabs):
        if inspect:
            header = match_header(rows, i) if raw is None else raw[i]
        elif raw is None:
            header = 1
        else:
            if not isinstance(raw[i], dict) or set(raw[i]) != {"header", "fields"}:
                raise ValidationError("无法读取运价导入选项，请重新选择。")
            header = raw[i]["header"]
        sheet = Sheet(i, name, header, rows)
        if not inspect:
            sheet.apply(sheet.fields if raw is None else raw[i]["fields"], len(tabs) > 1)
        sheets.append(sheet)
    return sheets, digest([s.base() for s in sheets])

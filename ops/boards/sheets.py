# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Bounded single-table exchange, preserving times and original row numbers."""

import base64
import csv
import io
from datetime import date, time
from hashlib import sha256

from rest_framework.exceptions import ValidationError

from ..files import open_sheet
from ..localization import message as localized
from .freight import ensure


def cells(data, width, limit):
    book = open_sheet(data, data_only=False)
    try:
        ensure(len(book.worksheets) == 1, "请使用单个工作表。")
        sheet = book.worksheets[0]
        ensure(
            (sheet.max_column or 0) <= width and (sheet.max_row or 0) <= limit + 1,
            localized("表格不能超过 {0} 列、{1} 条记录。请清除表外单元格。", width, limit),
        )
        sheet.reset_dimensions()
        for n, row in enumerate(sheet.iter_rows(), 1):
            ensure(len(row) <= width and n <= limit + 1, "表格超出行列限制。")
            ensure(
                not any(c.data_type in ("f", "e") for c in row),
                localized("第 {0} 行含公式或错误，请改为值。", n),
            )
            values = [
                c.value.isoformat() if isinstance(c.value, (date, time)) else c.value for c in row
            ]
            while values and values[-1] is None:
                values.pop()
            yield values
    finally:
        book.close()


def read(source, limit=200, width=40):
    binary = source.startswith("xlsx:")
    try:
        if binary:
            data = base64.b64decode(source[5:], validate=True)
            rows = cells(data, width, limit)
        else:
            data = source.encode("utf-8")
            rows = csv.reader(io.StringIO(source.removeprefix("\ufeff"), newline=""), strict=True)
        content = []
        for n, row in enumerate(rows, 1):
            ensure(
                n <= limit + 1 and len(row) <= width,
                localized("表格不能超过 {0} 列、{1} 条记录。", width, limit),
            )
            values = ["" if v is None else str(v).strip() for v in row]
            ensure(
                all(len(v) <= 2000 and "\x00" not in v for v in values),
                localized("第 {0} 行有过长或无效的内容。", n),
            )
            if n == 1 or any(values):
                content.append((n, values))
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError("无法读取表格，请使用单表 XLSX 或 UTF-8 CSV。") from exc
    ensure(len(content) > 1, "请提供列名和有效数据行。")
    header = content[0][1]
    ensure(
        header and all(header) and max(map(len, header)) <= 120, "请核对首行列名，每列 1–120 字。"
    )
    return sha256(data).hexdigest(), header, content[1:]


def message(error):
    if isinstance(error, dict):
        return " · ".join(k + " " + message(v) for k, v in error.items())
    if isinstance(error, (list, tuple)):
        return " · ".join(message(v) for v in error)
    return str(error)

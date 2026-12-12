# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Extract commercial invoice facts, retaining line numbers and competing values."""

import csv
import re
import unicodedata
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation

from ..boards.freight import amount_text, ensure
from ..regions import master_data

HEAD = {
    "reference": r"(?:(?:commercial\s*)?invoice(?:\s*(?:no\.?|number|#|ref\.?))?|(?:商业)?发票(?:号(?:码)?|编号))",
    "issued": r"(?:(?:invoice\s*)?date|开票日期|发票日期|日期)",
    "currency": r"(?:curr(?:ency)?|币种|货币|结算币种)",
    "total": r"(?:(?:(?:invoice|grand)\s*)?total(?:\s*amount)?|总金额|发票总额|合计金额|总计|合计)",
}
ALIASES = {
    "position": ["line", "position", "item no", "行号", "序号", "项号"],
    "sku": [
        "sku",
        "item code",
        "article",
        "part no",
        "model",
        "product code",
        "货号",
        "物料号",
        "商品号",
        "型号",
        "产品编号",
    ],
    "lot": ["lot", "batch", "lot no", "批号", "批次"],
    "description": [
        "description",
        "product",
        "item",
        "goods",
        "description of goods",
        "品名",
        "货名",
        "货物名称",
        "描述",
        "商品名称",
    ],
    "unit": ["unit", "uom", "units", "单位", "成交单位"],
    "quantity": ["qty", "quantity", "数量", "成交数量"],
    "unit_price": ["unit price", "单价"],
    "price": ["amount", "value", "total", "line total", "金额", "行金额", "总价", "货值"],
    "gross": ["gross", "gross weight", "gw", "毛重", "毛重千克"],
    "net": ["net weight", "net", "nw", "净重", "净重千克"],
    "packages": ["pieces", "packages", "pkgs", "ctns", "箱数", "包装件数", "件数"],
    "hs": ["commodity code", "hs code", "hs", "海关编码", "税号", "商品编码"],
    "country": ["origin", "made in", "country", "country of origin", "原产国", "原产地"],
}
NUMERIC = {"position", "quantity", "unit_price", "price", "gross", "net", "packages"}


def key(v):
    return re.sub(r"[\s._()/\-]", "", v.casefold()).removesuffix("kg")


HEADINGS = {key(s): col for col, choices in ALIASES.items() for s in choices}


def amount(s):
    s = s.strip()
    if not re.fullmatch(r"(?:[0-9]{1,14}|[0-9]{1,3}(?:,[0-9]{3}){1,4})(?:\.[0-9]{1,8})?", s):
        return ""
    try:
        n = Decimal(s.replace(",", ""))
        return amount_text(n) if 0 <= n < 10**14 else ""
    except InvalidOperation:
        return ""


def issued(s):
    try:
        return date.fromisoformat(s.strip().replace("/", "-").replace(".", "-")).isoformat()
    except ValueError:
        return ""


def header(line):
    for name, expr in HEAD.items():
        m = re.fullmatch(expr + r"(?:\s*[:=#|,\t]\s*|\s+)(.{1,110})", line, re.I)
        if m:
            s = m[1].strip()
            if name == "issued":
                return [(name, issued(s))]
            if name == "currency":
                return [(name, s.upper() if s.upper() in master_data()["currencies"] else "")]
            if name == "total":
                m = re.fullmatch(r"(?:([a-zA-Z]{3})\s*)?([\d.,]+)(?:\s*([a-zA-Z]{3}))?", s)
                result = [("total", amount(m[2]) if m else "")]
                if m:
                    result.extend(("currency", v.upper()) for v in (m[1], m[3]) if v)
                return result
            if name == "reference" and re.match(r"(?:date|total|amount)\b", s, re.I):
                continue
            return [(name, s[:100])]
    return []


def split(line, delimiter):
    if delimiter == "spaces":
        return re.split(r"\s{2,}", line)
    try:
        return [v.strip() for v in next(csv.reader([line], delimiter=delimiter, strict=True))]
    except (csv.Error, StopIteration):
        return []


def headings(line):
    for delim in ("\t", "|", ",", ";", "spaces"):
        cols = [HEADINGS.get(key(cell)) for cell in split(line, delim)]
        labels = [v for v in cols if v]
        if (
            len(labels) >= 2
            and len(set(labels)) == len(labels)
            and {"sku", "description"} & set(labels)
        ):
            return cols, delim
    return None


def extract(raw):
    values = defaultdict(list)
    rows = []
    issues = []
    columns = None
    for i, line in enumerate(raw.splitlines(), 1):
        line = unicodedata.normalize("NFKC", line).strip()
        if not line:
            continue
        if len(line) > 3000:
            issues.append([i, "size"])
            continue
        if candidate := headings(line):
            columns, sep = candidate
            continue
        facts = header(line)
        if facts:
            if any(k == "total" for k, _ in facts):
                columns = None
            for k, v in facts:
                if v:
                    values[k].append([v, i])
                else:
                    issues.append([i, k])
            continue
        if not columns:
            continue
        fields = split(line, sep)
        if len(fields) != len(columns):
            issues.append([i, "columns"])
            continue
        row = {"source_line": i}
        for col, cell in zip(columns, fields, strict=True):
            if not col or not cell:
                continue
            parsed = amount(cell) if col in NUMERIC else cell
            if parsed:
                row[col] = parsed
            else:
                issues.append([i, col])
        if not (row.get("sku") or row.get("description")):
            issues.append([i, "goods"])
            continue
        if "price" not in row and "unit_price" in row and "quantity" in row:
            extended = Decimal(row["quantity"]) * Decimal(row["unit_price"])
            if 0 < extended < 10**14:
                row["price"] = amount_text(extended)
                row["calculated"] = True
        rows.append(row)
        ensure(len(rows) <= 200, "单张发票超过 200 行，请拆分或改用批量处理。")
    result = {}
    for k, v in values.items():
        if len({x[0] for x in v}) == 1:
            result[k] = v[0][0]
        else:
            issues.append([v[-1][1], "conflict:" + k])
    return dict(header=result, found=dict(values), rows=rows, issues=issues[:80])

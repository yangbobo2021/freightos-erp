# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Extract candidate values without accepting them as accounting facts."""

import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation

from rest_framework.exceptions import ValidationError

from ..imports import read_cells
from ..money import formatted, require_amount

LABELS = {
    "note_ref": "credit note|credit note no|credit note number|credit memo|credit memo no|credit memo number|credit number|贷项通知|贷项通知单|贷项通知单号|贷记单号|贷项编号|红字发票号|红字发票号码",
    "original": "original|original invoice|original invoice number|original invoice no|original bill|original bill number|against invoice|invoice reference|原始账单号|原账单|原账单号|原发票|原发票号码|原票号|原发票号",
    "vendor": "supplier|vendor|payee|carrier|supplier name|供应商|公司|开票方|服务商|收款人|承运人",
    "reference": "invoice|invoice number|invoice no|invoice #|bill no|bill number|debit note|发票号|发票号码|账单号|单据号|对账单号",
    "issue_on": "date|invoice date|credit note date|credit date|贷项日期|issue date|bill date|账单日期|开票日期|开立日期|日期",
    "due_on": "due date|payment due|due|到期日|到期日期|付款期限",
    "currency": "currency|curr|ccy|币种|货币",
    "total": "total|credit amount|credit total|贷项合计|冲减合计|gross total|grand total|amount due|balance due|total amount|合计|总金额|总计|总额|价税合计|含税合计",
    "tax_total": "tax total|total tax|税额合计|总税额",
    "ref": "shipment|job|reference|ref|job no|shipment no|运单号|参考号|单票|业务编号|单票号|分单号|主单号|awb|bl|hbl|hawb|mawb|mbl|提单号|费用编号|charge id",
    "item": "item|service|description|charge|charge name|type|项目|费用|费用项目|费用项|费目|名称|费用名称|摘要",
    "amount": "amount|gross|line amount|gross amount|金额|含税价|含税金额|应付金额|价税小计|小计",
    "tax": "tax|vat|gst|税额|其中税额|内含税",
}
FIELDS = ("vendor", "reference", "issue_on", "due_on", "currency", "total", "tax_total")
LINE = ("ref", "item", "amount", "tax")
LIMIT = 100
NUM = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.\d{1,3})?"


def plain(v):
    return unicodedata.normalize("NFKC", "" if v is None else str(v)).strip()


def compact(s):
    return re.sub(r"[\s#./_-]", "", plain(s).lower())


ALIASES = {compact(v): k for k, names in LABELS.items() for v in names.split("|") + [k]}


def credit_label(line):
    return bool(
        re.match(
            r"^(?:credit\s+(?:note|memo)\b|贷项通知|贷记单|贷项编号|红字发票)", plain(line), re.I
        )
    )


def fields(d):
    return (*FIELDS, "original") if d.get("credit") else FIELDS


def alias(d, value):
    name = compact(value)
    k = ALIASES.get(name)
    if k == "note_ref":
        return "reference"
    if (
        d.get("credit")
        and k == "reference"
        and name
        in (
            "invoice",
            "invoicenumber",
            "invoiceno",
            "发票号",
            "发票号码",
        )
    ):
        return "original"
    return k


def money_text(v):
    match = re.fullmatch(
        r"(?:(?:[A-Z]{3}|[$€£¥])\s*)?(" + NUM + r")(?:\s*[A-Z]{3})?", plain(v).upper()
    )
    return match[1].replace(",", "") if match else plain(v)


def signed(v):
    s = plain(v).replace("−", "-").upper()
    negative = re.fullmatch(r"((?:[A-Z]{3}|[$€£¥])?\s*)-(.*)", s)
    if negative:
        value = money_text(negative[1] + negative[2].strip())
    elif s.startswith("(") and s.endswith(")"):
        value = money_text(s[1:-1])
    else:
        return money_text(v)
    return "-" + value if re.fullmatch(NUM, value) else plain(v)


def normalize(k, v, credit=False):
    s = plain(v)
    if k in ("amount", "total", "tax", "tax_total"):
        return signed(s) if credit else money_text(s)
    if k in ("issue_on", "due_on"):
        m = re.fullmatch(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})日?", s)
        if m:
            try:
                return date(*map(int, m.groups())).isoformat()
            except ValueError:
                pass
    if k == "currency":
        return s.upper()
    return s


def empty(credit=False):
    return {
        **dict.fromkeys(FIELDS, ""),
        "lines": [],
        "warnings": [],
        **({"credit": True, "original": ""} if credit else {}),
    }


def warn(d, note):
    if note not in d["warnings"]:
        d["warnings"].append(note)


def assign(d, key, value):
    if key in ("amount", "total"):
        code = re.fullmatch(r"([A-Za-z]{3})\s*" + NUM, plain(value)) or re.fullmatch(
            NUM + r"\s*([A-Za-z]{3})", plain(value)
        )
        if code:
            assign(d, "currency", code[1])
    if key not in fields(d) or not plain(value):
        return
    v = normalize(key, value, d.get("credit"))
    if d[key] and d[key] != v:
        warn(d, "conflict:" + key)
    else:
        d[key] = v


def line(d, mapping, number):
    if len(d["lines"]) >= LIMIT:
        warn(d, "limit")
        return
    if not any(plain(mapping.get(k)) for k in LINE):
        return
    for k, v in mapping.items():
        if k != "original":
            assign(d, k, v)
    values = {k: normalize(k, mapping.get(k), d.get("credit")) for k in LINE}
    if d.get("credit"):
        values["original"] = plain(mapping.get("original")) or d["original"]
    d["lines"].append({**values, "source": number})


def credit_fields(d):
    amounts = [
        (d, "total"),
        (d, "tax_total"),
        *((r, k) for r in d["lines"] for k in ("amount", "tax")),
    ]
    signs = {
        r[k].startswith("-") for r, k in amounts if re.fullmatch("-?" + NUM, r[k]) and Decimal(r[k])
    }
    if len(signs) > 1:
        warn(d, "mixed")
    elif signs == {True}:
        for row, key in amounts:
            row[key] = row[key].removeprefix("-")
        warn(d, "credit_sign")
    if any(not x["original"] for x in d["lines"]):
        warn(d, "missing:original")


def finish(d):
    credit = d.get("credit")
    if credit:
        credit_fields(d)
    for k in ("issue_on",) if credit else ("issue_on", "due_on"):
        try:
            date.fromisoformat(d[k])
        except ValueError:
            warn(d, "date:" + k)
    for k in ("vendor", "reference", "total", "currency"):
        if not d[k]:
            warn(d, "missing:" + k)
    if not d["lines"]:
        warn(d, "lines")
        return d
    try:

        def check(v, *, tax=False):
            if not re.fullmatch(NUM, v):
                raise ValueError
            return require_amount(v, d["currency"], positive=not tax)

        gross = sum(check(v["amount"]) for v in d["lines"])
        taxes = sum(check(v["tax"] or "0", tax=True) for v in d["lines"])
        if taxes > gross or any(
            Decimal(x["tax"] or "0") > Decimal(x["amount"]) for x in d["lines"]
        ):
            warn(d, "tax")
        if d["total"] and check(d["total"]) != gross:
            warn(d, "total")
        if d["tax_total"] and check(d["tax_total"], tax=True) != taxes:
            warn(d, "tax")
        d["calculated"] = formatted(gross, d["currency"])
    except (ValueError, InvalidOperation, ValidationError):
        warn(d, "money")
    return d


def table(filename, data, credit=False):
    d = empty(credit)
    columns = {}
    try:
        for pos, raw in enumerate(read_cells(filename, data), 1):
            cells = [plain(c) for c in raw]
            while cells and not cells[-1]:
                cells.pop()
            if not cells:
                continue
            if len(cells) > 32 or pos > 1001:
                raise ValidationError("每份供应商表格最多 1001 行、32 列。")
            if (
                not d.get("credit")
                and not d["lines"]
                and not columns
                and any(ALIASES.get(compact(c)) == "note_ref" or credit_label(c) for c in cells)
            ):
                d.update(credit=True, original="")
            labels = [alias(d, c) for c in cells]
            if "amount" in labels and ("item" in labels or "ref" in labels):
                columns = {k: i for i, k in enumerate(labels) if k}
                if len(columns) != len([k for k in labels if k]):
                    warn(d, "columns")
                continue
            first = next((i for i, c in enumerate(cells) if c), 0)
            if labels[first] in fields(d) and (
                not columns or labels[first] in ("total", "tax_total")
            ):
                vals = [v for v in cells[first + 1 :] if v]
                if vals:
                    assign(d, labels[first], vals[-1] if labels[first] == "total" else vals[0])
                    if (
                        labels[first] == "total"
                        and len(vals) > 1
                        and re.fullmatch("[A-Za-z]{3}", vals[0])
                    ):
                        assign(d, "currency", vals[0])
                continue
            if columns:
                row = {k: cells[i] if i < len(cells) else "" for k, i in columns.items()}
                if "amount" in row and row.get("item") and not row["amount"]:
                    warn(d, "incomplete")
                line(d, row, pos)
        if not columns:
            warn(d, "columns")
        return finish(d)
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError("表格结构无法核对，请检查编码、表头及单元格格式。") from exc


def text(source, credit=False):
    credit = credit or any(credit_label(s) for s in source.splitlines())
    d = empty(credit)
    # Require separators to distinguish a payment term or shipment number from an amount.
    for pos, raw in enumerate(source.splitlines(), 1):
        s = plain(raw)
        pair = re.fullmatch(r"([^:=]{1,48})[:=]\s*(.*)", s)
        if pair and (key := alias(d, pair[1])) in fields(d):
            assign(d, key, pair[2])
            continue
        if credit:
            note = re.fullmatch(
                r"(?:Credit (?:Note|Memo)(?:\s+(?:Number|No\.?|#))?|贷项通知单号|贷记单号)\s+(.+)",
                s,
                re.I,
            )
            if note:
                assign(d, "reference", note[1])
                continue
        prefix = re.fullmatch(r"(?:Invoice\s*(?:Number|No\.?|#)|发票号|账单号)\s+(.+)", s, re.I)
        if prefix:
            assign(d, "original" if credit else "reference", prefix[1])
            continue
        seg = [x.strip() for x in re.split(r"\s*[|;]\s*|\t+| {2,}", s) if x.strip()]
        if seg and alias(d, seg[0]) in fields(d):
            assign(d, alias(d, seg[0]), " ".join(seg[1:]))
            continue
        if (
            len(seg) in (3, 4, 5)
            and not ALIASES.get(compact(seg[0]))
            and re.fullmatch("-?" + NUM, signed(seg[-1]) if credit else money_text(seg[-1]))
        ):
            if len(seg) > 3 and re.fullmatch("[A-Za-z]{3}", seg[2]):
                assign(d, "currency", seg.pop(2))
            if len(seg) in (3, 4):
                line(d, dict(zip(LINE, seg, strict=False)), pos)
                continue
        entry = re.fullmatch(
            r"([\w./-]{3,90})\s+(.{1,100}?)\s+([A-Z]{3})\s+("
            + ("-?" if credit else "")
            + NUM
            + r")",
            s,
        )
        if entry and not ALIASES.get(compact(entry[1])):
            line(d, dict(ref=entry[1], item=entry[2], currency=entry[3], amount=entry[4]), pos)
    return finish(d)

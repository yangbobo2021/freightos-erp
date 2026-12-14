# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Local, line-grounded suggestions for one US container charge.

Only labels in the source are evidence. Contract days and computed fees are
deliberately absent from the inputs. Never infer certification or payer status.
"""

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal

from ..billing.identity import key
from ..payables import extract

LABELS = {
    "unit": "Container|Container no|Container number|Container #|Equipment no|箱号|集装箱号|设备编号",
    "bills": "B/L|BL no|Bill of lading|Bill of lading no|Master BL|MBL|提单号|提单号码|提单编号|主提单号",
    "port": "Discharge port|Port of discharge|POD|卸港代码|卸货港|卸货港代码|卸港",
    "agreement": "Agreement|Contract|Tariff|Service contract|Contract no|合同号|服务合同号|费率本|协议号",
    "rule": "Rule|Rate rule|Tariff rule|Item rule|条款号|费率条款|费率条款号",
    "free": "Free days|Free days allowed|Free time|免期天数|免费天数|允许免费天数|免期",
    "free_start": "Free time start|Free from|Start of free time|免费期开始|免期起日|免费起日",
    "free_end": "Free time end|Free through|Last free day|Last free date|LFD|免费期截止|免期止日|免费止日|最后免费日",
    "available": "Date of availability|Availability date|Available date|可提箱日|可提日|货物可提日",
    "return": "Earliest return date|Earliest return|ERD|最早还重日|最早还箱日",
    "contact": "Dispute contact|Claims contact|Mitigation contact|异议联系人|异议联系方式",
    "procedure": "Dispute instructions|Dispute URL|Dispute procedure|Dispute website|异议网址|异议指引网址|异议申请网址",
    "window": "Dispute window|Days to dispute|Dispute period|申请期限|异议期|异议申请天数|申请天数",
    "reply": "Resolution timeframe|Resolution period|Time to resolve|答复期限|处理期限",
    "bands": "Charge period|Billing period|Rate period|Charged days|计费区间|收费期间|计费期间|收费区间",
}
ALIASES = {
    extract.compact(word): field for field, words in LABELS.items() for word in words.split("|")
}
HEADERS = {
    "reference": "invoice",
    "issue_on": "issued",
    "due_on": "due",
    "currency": "currency",
    "total": "net",
    "vendor": "party",
}
DATE = r"\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?"
PERIOD = re.compile(
    rf"({DATE})(?:\s*(?:至|到|–|—|~|to|\.\.|-)\s*({DATE}))?"
    r"\s*(?:@|at|,|每[天日])\s*([A-Z]{3})?\s*(\d{1,10}(?:\.\d{1,3})?)"
    r"(?:\s*(?:/day|/天|/日|per day|每天|每日))?",
    re.I,
)
DAYS = re.compile(r"(\d{1,5})\s*(?:calendar days?|days?|天|个?自然日|日)?", re.I)


def stamp(raw):
    if re.fullmatch(DATE, raw):
        try:
            return date.fromisoformat(extract.normalize("issue_on", raw)).isoformat()
        except ValueError:
            return None


def period(raw, currency):
    match = PERIOD.fullmatch(raw)
    if not match:
        return
    head, end, code, amount = match.groups()
    first = stamp(head)
    last = stamp(end or head)
    if not first or not last or last < first or (code and code.upper() != currency):
        return
    return dict(first=first, last=last, rate=amount)


def normalize(field, raw, currency):
    if field in {"free_start", "free_end", "issued", "due", "earliest"}:
        return stamp(raw)
    if field in {"free", "window"}:
        m = DAYS.fullmatch(raw)
        if m and int(m[1]) <= (36500 if field == "free" else 3650):
            return int(m[1])
        return
    if field == "bands":
        return period(raw, currency)
    if field == "unit":
        v = re.sub(r"[\s-]", "", raw.upper())
        return v if re.fullmatch("[A-Z]{3}U[0-9]{7}", v) else None
    if field == "port":
        return raw.upper() if re.fullmatch("[a-zA-Z]{2}[a-zA-Z0-9]{3}", raw) else None
    if field == "currency":
        return raw.upper() if re.fullmatch("[a-zA-Z]{3}", raw) else None
    if field == "net":
        v = extract.money_text(raw)
        return v if re.fullmatch(r"\d{1,14}(\.\d{1,3})?", v) else None
    if field == "procedure" and not re.fullmatch(r"https?://\S+", raw, re.I):
        return
    limits = {
        "bills": 5000,
        "invoice": 100,
        "party": 160,
        "rule": 160,
        "contact": 240,
        "procedure": 800,
        "reply": 300,
    }
    return raw if raw and len(raw) <= limits.get(field, 120) else None


def pairs(source, flow):
    for n, source_line in enumerate(source.splitlines(), 1):
        line = extract.plain(source_line)
        pair = re.fullmatch(r"([^:=]{1,48})[:=]\s*(.*)", line)
        if not pair:
            continue
        raw_label, raw = pair.groups()
        field = ALIASES.get(extract.compact(raw_label)) or HEADERS.get(extract.alias({}, raw_label))
        if (
            not field
            or (field in ("available", "port") and flow != "import")
            or (field == "return" and flow != "export")
        ):
            continue
        if field in ("available", "return"):
            field = "earliest"
        yield n, field, raw.strip(), source_line[:320]


def equivalent(field, a, b):
    if field == "net":
        return Decimal(a) == Decimal(b)
    return key(str(a)) == key(str(b))


def enrich(result, source, flow):
    lines = []
    ambiguous = set()
    unlocated = []
    observed = defaultdict(list)
    values = result["values"]
    currency = values.get("currency", "")
    for n, field, raw, excerpt in pairs(source, flow):
        if len(lines) >= 300:
            ambiguous.update(observed)
            result["warnings"].append("line-limit")
            break
        value = normalize(field, raw, currency)
        lines.append(dict(line=n, field=field, excerpt=excerpt))
        if value is None:
            ambiguous.add(field)
        else:
            observed[field].append(value)
    for field in list(values):
        cleaned = normalize(field, extract.plain(values[field]), currency)
        if cleaned is None:
            ambiguous.add(field)
        else:
            values[field] = cleaned
            if not observed.get(field):
                unlocated.append(field)
    for field, entries in observed.items():
        if field == "bands":
            if len(entries) > 250:
                ambiguous.add(field)
            else:
                values[field] = entries
            continue
        candidate = values.get(field, entries[0])
        if any(not equivalent(field, it, candidate) for it in entries):
            ambiguous.add(field)
        else:
            values[field] = candidate
    for field in sorted(ambiguous):
        values.pop(field, None)
    result["warnings"].extend("verify:" + f for f in sorted(ambiguous))
    result["warnings"].extend("unlocated:" + f for f in unlocated)
    result.update(format=2, lines=lines, ambiguous=sorted(ambiguous), unlocated=unlocated)
    return result

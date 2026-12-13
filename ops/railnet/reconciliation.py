# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Compare a returned structured file or locate corroborating evidence in a reviewed document."""

import re
import unicodedata
from collections import defaultdict
from decimal import Decimal
from difflib import SequenceMatcher

from ..boards.freight import amount_text, ensure
from . import eurasia, mainland

NAMES = {
    "reference": "运单号|Consignment",
    "receipt": "回件号|Reply",
    "shipper": "托运人|Consignor",
    "consignee": "收货人|Consignee",
    "origin": "发站|Origin",
    "destination": "到站|Destination",
    "kg": "总毛重 kg|Gross kg",
    "pieces": "总件数|Packages",
    "wagon": "车号|Wagon",
    "container": "箱号|Container",
    "prior": "重办前单|Predecessor",
    "boundary": "转换站|Transition",
}
SYNONYMS = {
    "reference": (
        "运单号",
        "原运单号",
        "运单号码",
        "铁路运单号",
        "waybill",
        "consignment number",
        "consignment no",
        "waybill no",
    ),
    "receipt": ("回件号", "回执号", "回件编号", "受理回执", "reply reference", "receipt id"),
    "shipper": ("托运人", "发货人", "consignor", "shipper"),
    "consignee": ("收货人", "consignee"),
    "origin": ("发站", "始发站", "发站代码", "origin station", "departure station"),
    "destination": ("到站", "终到站", "到站代码", "destination station"),
    "boundary": ("转换站", "reconsignment point"),
    "prior": ("前单号", "前程单号", "previous consignment"),
    "kg": (
        "总毛重",
        "合计重量",
        "gross kg",
        "总重量",
        "总毛重 kg",
        "gross weight",
        "gross mass kg",
    ),
    "pieces": ("总件数", "合计件数", "total packages", "package count"),
    "wagon": ("车号", "货车号", "wagon", "wagon number"),
    "container": ("箱号", "集装箱号", "container", "container number"),
}
MEASURES = {
    "NumberOfCargoItems",
    "GrossMass",
    "NumberOfPackages",
    "LoadLimit",
    "NumberOfSeals",
    "kg",
    "pieces",
    "cube",
    "payload",
    "tare",
}


def text(value):
    return unicodedata.normalize("NFC", value).strip().replace("\r\n", "\n").replace("\r", "\n")


def numeric(value):
    return bool(re.fullmatch(r"[0-9]{1,20}(?:\.[0-9]{1,8})?", value))


def matches(value, want, number):
    a, b = text(value), text(want)
    return a == b or (number and numeric(a) and numeric(b) and Decimal(a) == Decimal(b))


def conclusion(issues, checked, trace=None):
    counts = {
        k: sum(r["severity"] == k for r in issues)
        for k in ("different", "missing", "extra", "verify")
    }
    return dict(
        checked=checked,
        issues=issues,
        trace=trace or [],
        counts=counts,
        blocked=any(counts[k] for k in ("different", "extra", "missing")),
    )


def discrepancy(key, label, level, expected, actual):
    return dict(key=key, label=label, severity=level, expected=expected, actual=actual)


def structured(h, data, fmt, ref):
    if fmt == "xml":
        ensure(h.format == "xml", "本交接约定不使用 XML。")
        facts = eurasia.read(data, h, ref)
    else:
        ensure(h.format == "xlsx" and fmt in ("xlsx", "csv"), "请上传约定的回件表。")
        facts = mainland.parse(data, fmt == "xlsx")
    ensure(len(h.coverage) + len(facts) <= 24000, "表内明细过多。")
    errors = []
    for key, label, src in h.coverage:
        expected = ref if key == mainland.REPLY else src
        if key not in facts:
            errors.append(discrepancy(key, label, "missing", expected, ""))
            continue
        heading, value = facts.pop(key)
        if heading != label:
            errors.append(discrepancy(key, label, "different", label, heading))
        number = label in MEASURES or key.split(".")[-1] in MEASURES
        if not matches(value, expected, number):
            errors.append(discrepancy(key, label, "different", expected, value))
    errors.extend(discrepancy(k, name, "extra", "", v) for k, (name, v) in facts.items())
    return conclusion(errors, len(h.coverage))


def targets(n, ref):
    f = n.facts
    values = {
        "reference": [n.reference],
        "receipt": [ref],
        "shipper": [f["shipper"]],
        "consignee": [f["consignee"]],
        "origin": [f["origin"]["code"], f["origin"]["name"]],
        "destination": [f["destination"]["code"], f["destination"]["name"]],
        "pieces": [str(sum(g["pieces"] for g in f["cargo"]))],
        "kg": [amount_text(sum(Decimal(g["kg"]) for g in f["cargo"]))],
    }
    if f["boundary"]:
        values["boundary"] = [f["boundary"]["code"], f["boundary"]["name"]]
    if f["prior"]:
        values["prior"] = [f["prior"]]
    for key, col in [("wagon", "vehicle"), ("container", "container")]:
        items = sorted({w[col] for w in f["wagons"] if w[col]})
        if items:
            values[key] = items
    return values


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def cleaned(key, s):
    if key in ("pieces", "kg"):
        suffix = r"\s*(件|pcs?|packages?)$" if key == "pieces" else r"\s*(kg|公斤|千克)$"
        v = re.sub(suffix, "", s.strip(), flags=re.I)
        if re.fullmatch(r"[1-9]\d{0,2}(,\d{3})+(\.\d+)?", v):
            v = v.replace(",", "")
        if numeric(v):
            return amount_text(Decimal(v))
    return normalized(s)


def extract(h, doc, ref):
    keys = {normalized(name): k for k, row in SYNONYMS.items() for name in row}
    f = targets(h.note, ref)
    found = defaultdict(list)
    probable = defaultdict(list)
    lines = re.split(r"[\n\r|;；]+", doc.text)
    samples = set()
    for i, line in enumerate(lines, 1):
        line = unicodedata.normalize("NFKC", line).strip()
        pair = re.split(r"\s*[:=]\s*|\s{2,}", line, 1)
        if len(pair) != 2 or not pair[1] or len(pair[0]) > 60:
            continue
        key = normalized(pair[0]).removesuffix(".")
        if key in keys:
            found[keys[key]].append((pair[1], i))
        elif len(samples) < 70 and key not in samples:
            samples.add(key)
            score, k = max(
                (SequenceMatcher(None, key, name).ratio(), target) for name, target in keys.items()
            )
            if score >= 0.78 and k in f:
                probable[k].append((line, i))
    issues = []
    trace = []
    for k, vals in f.items():
        multi = k in ("wagon", "container")
        expected = {cleaned(k, x) for x in vals}
        actual = set()
        for value, line in found[k]:
            actual.add(cleaned(k, value))
            trace.append(
                dict(label=k, line=line, value=value[:300], match=cleaned(k, value) in expected)
            )
        missing = not actual or multi and expected - actual
        level = (
            "different"
            if actual - expected
            else "missing"
            if missing and k == "reference"
            else "verify"
            if missing
            else ""
        )
        if level:
            suggestions = found[k] or probable[k]
            detail = " · ".join(str(i) + " — " + v for v, i in suggestions)[:480]
            issues.append(discrepancy(k, k, level, " / ".join(vals), detail))
    for key in sorted(set(found) - set(f)):
        issues.append(
            discrepancy(key, key, "extra", "", " · ".join(v for v, i in found[key])[:480])
        )
    ensure(len(trace) <= 500, "请按单份原始回件核实。")
    return conclusion(issues, len(f), trace)

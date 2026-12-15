# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Keep aligned packing lines out of single-value extraction.

A pasted table is weaker evidence than a signed file. Only suggest explicit
totals checked against its detail. Never combine two tables into one shipment.
"""

import csv
import re
from dataclasses import dataclass

from ..loadsheet.calculation import KEYS, summarize
from ..loadsheet.headings import MAX_ROWS, NUMBERS, heading
from ..loadsheet.reader import COL_LIMIT, table

GAP = re.compile(r" {2,}")
HEADER = re.compile(
    r"件数|包装数量|箱数|毛重|净重|重量|净质量|品名|货名|体积|方数|packages?|pkgs?|ctns?|cartons?|weight|gross|volume|cbm|goods|net wt|g[.]?w",
    re.I,
)
MEASURE = re.compile(
    r"[\d.,]+\s*(?:CTNS?|cartons?|PCS|packages?|pkgs?|件|箱|kg[s]?|lb[s]?|千克|公斤|磅|CBM|m[³3]|方|立方米)",
    re.I,
)
CELL = re.compile(r"[\d.,]+(?:\s*[A-Za-z0-9³.件箱包吨千克公斤磅立方米]+)?")
HAS_VALUE = re.compile(r"(?<![mM])\d")
SEPS = ("\t", "|", "  ", ",", ";")


@dataclass
class Region:
    first: int
    last: int
    state: str
    totals: dict

    def notice(self, source):
        return dict(
            source=source,
            first=self.first,
            last=self.last,
            status=self.state,
            fields=list(self.totals),
        )


def cells(text, sep):
    if sep == "  ":
        return GAP.split(text.strip(), maxsplit=COL_LIMIT)
    if sep in (",", ";") and '"' in text:
        try:
            return next(csv.reader([text], delimiter=sep, strict=True))
        except (csv.Error, StopIteration):
            return []
    return [c.strip() for c in text.split(sep, COL_LIMIT)]


def header(parts):
    if len(parts) < 2:
        return False
    keys = set()
    for cell in parts:
        if not cell or len(cell) > 100 or HAS_VALUE.search(cell):
            continue
        if col := heading(cell):
            keys.add(col["key"])
    return len(keys) >= 2 and bool(keys.intersection(NUMBERS))


def aligned(parts):
    return (
        len(parts) >= 2
        and sum(bool(CELL.fullmatch(c)) for c in parts) >= 2
        and any(MEASURE.fullmatch(c) for c in parts)
    )


def identify(raw):
    hit = HEADER.search(raw) is not None
    for sep in SEPS:
        if sep not in raw:
            continue
        parts = cells(raw, sep)
        if hit and header(parts):
            return sep, parts, True
        if aligned(parts):
            return sep, parts, False
    return None


def audit(first, last, rows, has_header):
    if not has_header:
        return Region(first, last, "unlabelled", {})
    if last - first > MAX_ROWS + 1:
        return Region(first, last, "limit", {})
    result = table("Text", rows, [])
    if not result or result.get("issues"):
        return Region(first, last, "layout", {})
    if result.pop("single_record", False):
        return Region(first, last, "missing", {})
    measured = summarize(dict(**result, checksum=""))
    if not measured["total_row"]:
        return Region(first, last, "missing", {})
    if not measured["usable"] or measured["total_row"] != last:
        return Region(first, last, "check", {})
    totals = {
        k: str(measured["totals"][k])
        for k in KEYS
        if k in measured["reported"] and k in measured["totals"]
    }
    if not totals:
        return Region(first, last, "missing", {})
    return Region(first, last, "checked", totals)


def scan(lines):
    blocks = []
    i = 0
    while i < len(lines):
        raw = lines[i]
        shape = identify(raw)
        if not shape:
            i += 1
            continue
        sep, parts, has_header = shape
        rows = [(i + 1, parts, False)]
        j = i + 1
        while j < len(lines) and sep in lines[j]:
            row = cells(lines[j], sep)
            if not has_header and not aligned(row):
                break
            if len(row) < 2 or (
                len(row) != len(parts) and not any(re.search(r"[0-9]", v) for v in row)
            ):
                break
            if len(rows) <= MAX_ROWS + 1:
                rows.append((j + 1, row, False))
            j += 1
        if has_header or len(rows) > 1:
            blocks.append(audit(i + 1, j, rows, has_header))
        i = j
    if len(blocks) > 1:
        for region in blocks:
            region.state = "multiple"
            region.totals = {}
    return blocks


def notices(text, source="body"):
    return [b.notice(source) for b in scan(text.splitlines())[:8]]


def mail_notes(mail):
    found = notices(mail.body)
    if mail.edition:
        for revision, text in mail.replies.order_by("-edition").values_list("edition", "body")[:20]:
            found.extend({**row, "edition": revision} for row in notices(text))
    for name, text, edition in (
        mail.attachments.filter(replaced_by_id=None, mime__in=("application/pdf", "text/plain"))
        .order_by("id")
        .values_list("filename", "text", "reply__edition")[:20]
    ):
        found.extend({**row, "edition": edition} for row in notices(text, name))
    return found[:12]

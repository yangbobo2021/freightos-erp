# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read original cells; the document's search text intentionally omits empty cells."""

import csv
import hashlib
import io
import re

from defusedxml.ElementTree import iterparse
from rest_framework.exceptions import ValidationError

from ..files import TYPES, open_sheet
from .calculation import summarize, summary
from .headings import columns

ROW_LIMIT = 700
COL_LIMIT = 40
SHEET_LIMIT = 6
CELL_LIMIT = 256


def excel_flags(book, sheet):
    """Streaming mode includes hidden cells, but does not expose the hidden state."""
    flags = []
    with book._archive.open(sheet._worksheet_path) as source:
        for _, element in iterparse(source, events=("end",)):
            name = element.tag.rsplit("}", 1)[-1]
            if name in ("row", "col") and element.get("hidden") in ("1", "true"):
                flags.append((int(element.get("r", 0)), "", "hidden"))
            if name == "row" and int(element.get("r", 0)) > ROW_LIMIT:
                flags.append((ROW_LIMIT + 1, "", "limit"))
                break
            if (
                name == "c"
                and (addr := element.get("r"))
                and not re.fullmatch(r"(?:[A-Z]|A[A-N])\d+", addr)
            ):
                flags.append((0, "", "limit"))
                break
            if len(flags) > 100:
                break
            element.clear()
    return flags


def excel(data):
    book = open_sheet(data, data_only=False)
    try:
        overflow = len(book.worksheets) > SHEET_LIMIT
        for sheet in book.worksheets[:SHEET_LIMIT]:
            issues = []
            if sheet.sheet_state != "visible":
                issues.append((0, "", "hidden"))
            if overflow or (sheet.max_row or 0) > ROW_LIMIT or (sheet.max_column or 0) > COL_LIMIT:
                issues.append((0, "", "limit"))

            def rows(sheet=sheet):
                for n, row in enumerate(sheet.iter_rows(max_row=ROW_LIMIT, max_col=COL_LIMIT), 1):
                    yield (
                        n,
                        [cell.value for cell in row],
                        any(cell.data_type in ("f", "e") for cell in row),
                    )

            found = table(sheet.title, rows(), issues)
            if found:
                found["issues"].extend(excel_flags(book, sheet))
                yield found
    finally:
        book.close()


def csv_grid(data):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("gb18030")
    for delimiter in (",", "\t", ";"):
        issues = []

        def rows(delimiter=delimiter, issues=issues):
            reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
            try:
                while True:
                    start = reader.line_num + 1
                    row = next(reader, None)
                    if row is None:
                        break
                    if reader.line_num > ROW_LIMIT:
                        issues.append((start, "", "limit"))
                        break
                    yield start, row, False
            except csv.Error:
                issues.append((reader.line_num, "", "file"))

        if found := table("CSV", rows(), issues):
            yield found
            break


def table(sheet, rows, issues):
    result = None
    before = False
    for n, values, formula in rows:
        if len(values) > COL_LIMIT:
            issues.append((n, "", "limit"))
        cells = ["" if v is None else str(v).strip() for v in values[:COL_LIMIT]]
        if not any(cells):
            continue
        if any(len(s) > CELL_LIMIT or "\0" in s for s in cells):
            issues.append((n, "", "limit"))
        cells = [s[:CELL_LIMIT].replace("\0", "") for s in cells]
        unsafe = formula or any(s.startswith("=") for s in cells)
        if cols := columns(cells):
            if result:
                issues.append((n, "", "multiple"))
                break
            if unsafe:
                issues.append((n, "", "formula"))
            if cells[0] == "unit":
                from ..portal.packing import COLUMNS

                if [s for s in cells if s] == list(COLUMNS):
                    for col in cols:
                        if col["key"] in ("weight", "net", "volume"):
                            col["unit"] = "m3" if col["key"] == "volume" else "kg"
            result = dict(sheet=sheet, columns=cols, header=n, rows=[], issues=issues)
        elif result:
            result["rows"].append((n, cells, unsafe))
        else:
            before = True
    if not result:
        return
    # Retain legacy two-row, single-record label/value forms.
    if (
        not before
        and not issues
        and len(result["rows"]) == 1
        and not result["rows"][0][2]
        and all(
            c["key"] in ("packages", "weight", "volume") and not c["unit"] and not c["each"]
            for c in result["columns"]
        )
    ):
        result["single_record"] = True
    return result


def inspect_blob(file):
    if file.get("mime") not in (TYPES[".xlsx"], TYPES[".csv"]):
        return {}
    try:
        data = bytes(file["data"])
        tables = excel(data) if file["mime"] == TYPES[".xlsx"] else csv_grid(data)
        selected = None
        for candidate in tables:
            if selected:
                selected["issues"].append((0, "", "multiple"))
                continue
            selected = candidate
        if not selected or (selected.pop("single_record", False) and not selected["issues"]):
            return {}
        return summarize(dict(**selected, checksum=hashlib.sha256(data).hexdigest()))
    except ValidationError:
        raise
    except Exception as error:
        raise ValidationError("无法解析表格，请检查格式和编码。") from error


def analyze(file):
    result = inspect_blob(file)
    if result:
        file["loadsheet"] = summary(result)
    return result

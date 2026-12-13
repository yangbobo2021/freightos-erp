# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Write typed report tables, preserving references and high-precision decimals as text."""

from decimal import Decimal
from tempfile import SpooledTemporaryFile

from django.http import FileResponse
from rest_framework.exceptions import ValidationError


def as_cell(sheet, value, *, shade=None, header=False):
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Font, PatternFill

    c = WriteOnlyCell(sheet)
    if isinstance(value, Decimal):
        if len(value.as_tuple().digits) > 15:
            value = format(value, "f")
            c.alignment = Alignment(horizontal="right")
        else:
            scale = max(0, -value.as_tuple().exponent)
            style = "#,##0" + ("." + "0" * scale if scale else "")
            c.number_format = style + ";[Red](" + style + ");" + style
    if isinstance(value, str):
        if len(value) > 32767:
            raise ValidationError("单个字段过长，无法完整导出到工作簿。")
        c.value = ILLEGAL_CHARACTERS_RE.sub(" ", value)
        c.data_type = "s"
    else:
        c.value = value
    if header:
        c.font = Font(bold=True, color="FFFFFF")
        c.alignment = Alignment(vertical="center")
        shade = "13554F"
    if shade:
        c.fill = PatternFill("solid", fgColor=shade)
    return c


def sheet(book, title, caption, columns, rows):
    from openpyxl.utils import get_column_letter

    ws = book.create_sheet(title=title)
    ws.freeze_panes = "B3"
    ws.sheet_view.showGridLines = False
    for i, (_, width) in enumerate(columns, 1):
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.row_dimensions[1].height = 24
    ws.row_dimensions[2].height = 24
    ws.append([as_cell(ws, caption, shade="DAF0EC")])
    ws.append([as_cell(ws, key, header=True) for key, width in columns])
    count = 2
    for values in rows:
        count += 1
        if count > 1048576:
            raise ValidationError("超出单表行数，请按期间或往来方分批导出。")
        shade = "F2F7F8" if count % 2 == 0 else None
        ws.append([as_cell(ws, v, shade=shade) for v in values])
    ws.auto_filter.ref = f"A2:{get_column_letter(len(columns))}{count}"
    ws.print_title_rows = "1:2"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToHeight = 0
    ws.page_setup.fitToWidth = 1


def export(filename, tables):
    from openpyxl import Workbook

    book = Workbook(write_only=True)
    for table in tables:
        sheet(book, *table)
    body = SpooledTemporaryFile(max_size=16 * 1024 * 1024, mode="w+b")
    try:
        book.save(body)
        body.seek(0)
        res = FileResponse(
            body,
            as_attachment=True,
            filename=filename + ".xlsx",
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        res["Cache-Control"] = "private, no-store"
        return res
    except BaseException:
        body.close()
        raise

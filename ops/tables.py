# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Workbook styles and audited inserts shared between approved table imports."""

import io

from django.http import HttpResponse
from django.utils import timezone

from .access import record_event
from .models import Audit, Customer, Rate

LIMIT = 1000


def blank_table(kind, en, columns, required):
    return workbook(kind, en, [(kind, columns, required, {})])


def workbook(kind, en, tabs):
    from openpyxl import Workbook

    book = Workbook()
    book.remove(book.active)
    for title, columns, required, dropdowns in tabs:
        style(book.create_sheet(title), en, columns, required, dropdowns)
    out = io.BytesIO()
    book.save(out)
    response = HttpResponse(
        out.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="portfold-{kind}.xlsx"'
    return response


def style(sheet, en, columns, required, dropdowns):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    sheet.freeze_panes = "A2"
    sheet.row_dimensions[1].height = 27
    for index, (key, label) in enumerate(columns.items(), 1):
        col = get_column_letter(index)
        c = sheet.cell(1, index, key if en else label)
        c.font = Font(name="Calibri", color="FFFFFF", bold=True)
        c.fill = PatternFill("solid", fgColor="006D65" if key in required else "536874")
        c.alignment = Alignment(horizontal="center", vertical="center")
        sheet.column_dimensions[col].width = (
            32 if key in ("name", "address", "email", "notes") else 18
        )
        sheet.column_dimensions[col].number_format = (
            "yyyy-mm-dd"
            if key.startswith("valid_")
            else "0.00#"
            if key in ("buy", "sell", "minimum_buy", "minimum_sell", "increment", "threshold")
            else "General"
            if key in ("transit_days", "terms_days", "divisor")
            else "@"
        )
        options = dropdowns.get(key, ("true", "false") if key == "active" else ())
        if options:
            validation = DataValidation(
                type="list",
                formula1='"' + ",".join(options) + '"',
                allow_blank=key not in required,
                showErrorMessage=True,
            )
            sheet.add_data_validation(validation)
            validation.add(f"{col}2:{col}{5001 if 'threshold' in columns else LIMIT + 1}")
    sheet.auto_filter.ref = sheet.dimensions


def save_rows(request, kind, rows, checksum):
    model, prefix = (Customer, "C") if kind == "customers" else (Rate, "R")
    space = request.workspace
    label = f"{prefix}{timezone.localdate():%y}"
    batch = record_event(request, space, "import_batch", kind, count=len(rows), checksum=checksum)
    records_to_save = [
        model(workspace=space, number=label + str(space.sequence + i).zfill(5), **row)
        for i, (_, row) in enumerate(rows, 1)
    ]
    model.objects.bulk_create(records_to_save, batch_size=100)
    space.sequence += len(rows)
    space.save(update_fields=["sequence"])
    Audit.objects.bulk_create(
        [
            Audit(
                workspace=space,
                user=request.user,
                action="import",
                resource=model._meta.model_name,
                target=obj.pk,
                label=obj.number,
                changes={"batch": batch.pk, "row": n},
            )
            for obj, (n, _) in zip(records_to_save, rows, strict=True)
        ],
        batch_size=100,
    )
    return batch, records_to_save

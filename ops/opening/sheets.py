# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Spreadsheet contract for forwarding files already under way."""

import io
from datetime import date, datetime

from django.http import HttpResponse
from rest_framework.exceptions import ValidationError

from ..files import open_sheet
from ..imports import read_table
from ..localization import message as localized
from ..models import Stage
from ..movement import EQUIPMENT, Category, Direction, Mode

LANE = dict(mode="运输方式", direction="业务方向", origin="起运地", destination="目的地")
KEY = dict(external="原单票号")
FIELDS = {
    "jobs": dict(
        **KEY,
        opened_on="原建单日",
        party_number="港序单位编号",
        party="客户名称",
        **LANE,
        category="货类",
        equipment="装载单元",
        quantity="单元数",
        stage="当前节点",
        master="原主单记录号",
        consol="已有港序集运编号",
        direct="直单",
        booking="订舱或预报号",
        hbl="分单号",
        reference="客户参考",
        shipper="发货人",
        consignee="收货人",
        goods="品名",
        packages="件数",
        weight="毛重 kg",
        volume="体积 m³",
        incoterm="贸易术语",
        ready_on="备妥日",
        owner="接手人账号",
        followup="交接待办",
        due_on="待办到期日",
        notes="备注",
    ),
    "masters": dict(
        master="原主单记录号",
        **LANE,
        carrier="承运人",
        vessel="运输工具",
        voyage="班次",
        mbl="主单号",
        etd="预计启运日",
        eta="预计到达日",
        cutoff="截关日",
        notes="备注",
    ),
    "events": dict(**KEY, stage="节点", occurred_on="发生日", evidence="依据"),
    "boxes": dict(**KEY, code="柜号", seal="封志"),
    "cargo": dict(
        **KEY,
        goods="品名",
        category="货类",
        country="原产地",
        packages="件数",
        package_type="包装",
        weight="毛重 kg",
        volume="体积 m³",
        net="净重 kg",
        marks="唛头",
        planned_unit="单元序号",
        sku="货号",
        hs_code="归类参考",
        lot="批次",
        serial="序列号",
        currency="币种",
        value="货值",
        temp_min="温度下限",
        temp_max="温度上限",
        clearance_ref="专项核验凭据",
        notes="备注",
    ),
    "legs": dict(
        **KEY,
        sequence="段序",
        mode="运输方式",
        origin="起运地",
        destination="目的地",
        carrier="承运人",
        service="班次",
        reference="承运参考",
        depart_at="预计启运时刻",
        arrive_at="预计到达时刻",
        departed_at="实际启运时刻",
        dispatch_evidence="启运凭据",
        arrived_at="实际到达时刻",
        arrival_evidence="到达凭据",
    ),
}
REQUIRED = {
    k: set(v.split())
    for k, v in {
        "jobs": "external opened_on party_number party mode direction origin destination category equipment quantity stage direct",
        "masters": "master mode direction origin destination carrier vessel voyage etd eta",
        "events": "external stage occurred_on evidence",
        "boxes": "external code",
        "cargo": "external goods category country packages package_type weight volume",
        "legs": "external sequence mode origin destination carrier service depart_at arrive_at",
    }.items()
}
SHEETS = dict(jobs="单票", masters="主单", events="节点", boxes="货柜", cargo="货物", legs="分段")
LIMITS = dict(jobs=100, masters=100, events=700, boxes=1000, cargo=1000, legs=1000)
STAGES = {k: v for k, v in Stage.choices if k not in (Stage.CANCELLED, Stage.CLOSED)}
MAPS = dict(
    mode=dict(Mode.choices),
    direction=dict(Direction.choices),
    category=dict(Category.choices),
    stage=STAGES,
    direct={"true": "是", "false": "否"},
)
DATE = {"etd", "eta", "cutoff", "due_on", "opened_on", "occurred_on", "ready_on"}


def template(en):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    book = Workbook()
    book.remove(book.active)
    for name, fields in FIELDS.items():
        tab = book.create_sheet(name if en else SHEETS[name])
        tab.freeze_panes = "B2"
        tab.row_dimensions[1].height = 28
        for index, (key, zh) in enumerate(fields.items(), 1):
            col = get_column_letter(index)
            required = key in REQUIRED[name]
            label = key if en else zh
            cell = tab.cell(1, index, label)
            cell.font = Font(name="Calibri", bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="006D65" if required else "536874")
            cell.alignment = Alignment(horizontal="center")
            column = tab.column_dimensions[col]
            column.width = max(
                len(label) + 4 if en else len(label) * 2 + 4,
                32
                if key.endswith("_at") or key in ("evidence", "notes", "followup", "party")
                else 18,
            )
            column.number_format = "yyyy-mm-dd" if key in DATE else "@"
            options = MAPS.get(key, {})
            codes = list(options if en else options.values())
            if key == "equipment":
                codes = [k for k, _ in EQUIPMENT]
            if codes:
                items = ",".join(codes)
                assert len(items) <= 255
                rule = DataValidation(
                    type="list",
                    formula1=f'"{items}"',
                    allow_blank=not required,
                    showErrorMessage=True,
                )
                tab.add_data_validation(rule)
                rule.add(f"{col}2:{col}{LIMITS[name] + 1}")
        tab.auto_filter.ref = tab.dimensions
    data = io.BytesIO()
    book.save(data)
    response = HttpResponse(
        data.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = 'attachment; filename="portfold-opening-shipments.xlsx"'
    return response


def cell_text(key, value):
    if value is None:
        return ""
    if isinstance(value, datetime) and key in DATE:
        value = value.date()
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


def parse(sheet, name):
    fields = FIELDS[name]
    aliases = {k: k for k in fields} | {v.lower(): k for k, v in fields.items()}
    if (sheet.max_column or 0) > len(fields) or (sheet.max_row or 0) > LIMITS[name] + 1:
        raise ValidationError(
            localized(
                "工作表 {0} 超出范围，每表至多 {1} 行数据，请清除表外单元格。",
                sheet.title,
                LIMITS[name],
            )
        )
    result = []
    header = None
    for n, cells in enumerate(
        sheet.iter_rows(max_col=len(fields) + 1, max_row=LIMITS[name] + 2), 1
    ):
        if any(c.data_type in ("e", "f") for c in cells):
            raise ValidationError(
                localized("工作表 {0} 第 {1} 行存在公式或错误，请粘贴为值。", sheet.title, n)
            )
        values = [c.value for c in cells]
        while values and not str(values[-1] if values[-1] is not None else "").strip():
            values.pop()
        if n == 1:
            header = [aliases.get(str(v).strip().lower()) for v in values]
            if (
                None in header
                or len(set(header)) != len(header)
                or not REQUIRED[name].issubset(header)
            ):
                raise ValidationError(localized("请核对工作表 {0} 的表头及必填列。", sheet.title))
            continue
        if not values:
            continue
        if len(values) > len(header) or n > LIMITS[name] + 1:
            raise ValidationError(localized("工作表 {0} 第 {1} 行超出模板范围。", sheet.title, n))
        row = {k: cell_text(k, v) for k, v in zip(header, values, strict=False)}
        result.append((n, {k: v for k, v in row.items() if v}))
    return result


def tables(filename, blob):
    all_rows = {k: [] for k in FIELDS}
    if filename.lower().endswith(".csv"):
        rows = read_table(filename, blob, FIELDS["jobs"], REQUIRED["jobs"])
        if rows[-1][0] > LIMITS["jobs"] + 1:
            raise ValidationError(
                localized(
                    "工作表 {0} 超出范围，每表至多 {1} 行数据，请清除表外单元格。",
                    "jobs",
                    LIMITS["jobs"],
                )
            )
        all_rows["jobs"] = rows
        return all_rows
    if not filename.lower().endswith(".xlsx"):
        raise ValidationError("请使用在办单票工作簿或单票 CSV。")
    names = {v: k for k, v in SHEETS.items()} | {k: k for k in FIELDS}
    try:
        book = open_sheet(blob, data_only=False)
        seen = set()
        try:
            for tab in book.worksheets:
                name = names.get(tab.title.strip().lower())
                if not name or name in seen or tab.sheet_state != "visible":
                    raise ValidationError("只接受模板所列的可见工作表，每类至多一张。")
                seen.add(name)
                all_rows[name] = parse(tab, name)
        finally:
            book.close()
    except ValidationError:
        raise
    except Exception as error:
        raise ValidationError("无法解析表格，请检查格式和编码。") from error
    if not all_rows["jobs"]:
        raise ValidationError("请提供有数据的单票工作表。")
    return all_rows


def normalize(row):
    data = row.copy()
    for k in data.keys() & MAPS.keys():
        choices = MAPS[k]
        code = data[k].lower()
        data[k] = {label: name for name, label in choices.items()}.get(code, code)
    return data

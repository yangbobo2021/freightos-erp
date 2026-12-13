# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Portfold worksheet for an authorised Chinese domestic rail handover."""

import base64
import io
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils.exceptions import IllegalCharacterError
from rest_framework.exceptions import ValidationError

from ..boards.freight import amount_text, ensure
from ..boards.sheets import read

COLUMNS = ["字段代码", "核对项目", "承运资料"]
FORMAT = "PF-CN-R1"
REPLY = "return.reference"
MAX = 6000


def items(n, profile, reply=""):
    f, t = n.facts, n.terms
    cargo = f["cargo"]
    result = []

    def add(key, name, value):
        result.append([key, name, str(value) if value is not None else ""])

    add("format", "交接约定", FORMAT)
    add("channel", "办理渠道", profile["channel"])
    add("member", "受托单位", profile["partner"])
    add("contract", "协议依据", profile["agreement"])
    add("reference", "运单号", n.reference)
    add("edition", "版次", n.edition)
    add("prior", "重办前单号", f["prior"])
    add("issued", "制单日期", n.issued)
    add("place", "制单地点", t["place"])
    add("issuer", "承运企业", f["carrier"])
    add("booking", "受理号", f["booking"])
    add("shipper", "托运人", f["shipper"])
    add("consignor_address", "托运人地址", t["consignor_address"])
    add("consignor_contact", "托运人联系方式", t["consignor_contact"])
    add("consignee", "收货人", f["consignee"])
    add("consignee_address", "收货人地址", t["consignee_address"])
    add("consignee_contact", "收货人联系方式", t["consignee_contact"])
    add("agent", "经办人", t["agent"])
    add("agent_contact", "经办人联系方式", t["agent_contact"])
    for key, name in [("origin", "发站"), ("destination", "到站")]:
        row = f[key]
        for col, label in [
            ("name", "名称"),
            ("code", "站码"),
            ("yard", "专用线"),
            ("operator", "所属运输企业"),
        ]:
            add(key + "." + col, name + label, row[col])
    add("takeover", "约定承运日期", n.takeover)
    add("deadline", "运到期限", f["deadline"])
    add("payment", "运费及付费约定", t["payment"])
    add("cover", "车封及篷布号", t["cover"])
    add("terms", "运输条件", t["terms"])
    add("special", "专项材料", t["special"])
    add("instructions", "委托要求", f["requested"])
    add("attachments", "随附材料说明", t["attachments_statement"])
    add("total.pieces", "总件数", sum(x["pieces"] for x in cargo))
    add("total.kg", "总毛重 kg", amount_text(sum(Decimal(x["kg"]) for x in cargo)))
    groups = [
        (
            "service",
            "区段",
            f["services"],
            [
                ("service", "车次"),
                ("carrier", "运营方"),
                ("origin", "发站"),
                ("destination", "到站"),
            ],
        ),
        (
            "goods",
            "货项",
            cargo,
            [
                ("mark", "货批"),
                ("goods", "品名"),
                ("category", "货类"),
                ("packing", "包装"),
                ("pieces", "件数"),
                ("kg", "毛重 kg"),
                ("cube", "体积 m³"),
            ],
        ),
        (
            "wagon",
            "配载",
            f["wagons"],
            [
                ("mark", "货批"),
                ("leg", "原段序"),
                ("vehicle", "车号"),
                ("kind", "货车类型"),
                ("model", "车型"),
                ("payload", "标记载重 kg"),
                ("container", "箱号"),
                ("size", "箱型"),
                ("seal", "封志"),
                ("tare", "箱及辅材 kg"),
            ],
        ),
        (
            "document",
            "附件",
            t["attachments"],
            [
                ("label", "名称"),
                ("reference", "编号"),
                ("held_by", "保管方式"),
                ("checksum", "摘要"),
            ],
        ),
    ]
    for key, title, rows, cols in groups:
        for i, row in enumerate(rows, 1):
            for col, label in cols:
                add(f"{key}.{i}.{col}", f"{title} {i} · {label}", row[col])
    add(REPLY, "回件编号（承运方填写）", reply)
    ensure(len(result) <= MAX, "明细过多，请按货批及运段拆分交接。")
    ensure(all(len(x[2]) <= 2000 for x in result), "请缩短超长说明或改用核准引用。")
    return result


def workbook(rows):
    book = Workbook()
    ws = book.active
    ws.title = "电子交接核对"
    ws.freeze_panes = "C2"
    for key, length in [("A", 28), ("B", 34), ("C", 58)]:
        ws.column_dimensions[key].width = length
    try:
        for i, row in enumerate([COLUMNS, *rows], 1):
            ws.row_dimensions[i].height = max(
                25, min(240, 20 * (1 + len(row[2]) // 28 + row[2].count("\n")))
            )
            for j, txt in enumerate(row, 1):
                cell = ws.cell(i, j, txt or "")
                cell.data_type = "s"
                cell.number_format = "@"
                cell.alignment = Alignment(vertical="center", wrap_text=True, indent=1)
                cell.font = Font(
                    name="Calibri", bold=i == 1 or j == 2, color="FFFFFF" if i == 1 else "324B56"
                )
                color = (
                    "00695E"
                    if i == 1
                    else "FDEFC5"
                    if row[0] == REPLY and j == 3
                    else "EFF7F5"
                    if i % 2 == 0
                    else "FFFFFF"
                )
                cell.fill = PatternFill("solid", fgColor=color)
        ws.auto_filter.ref = ws.dimensions
        ws.print_title_rows = "1:1"
        ws.sheet_view.showGridLines = False
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        result = io.BytesIO()
        book.save(result)
        return result.getvalue()
    except (IllegalCharacterError, ValueError) as exc:
        raise ValidationError("资料中有无法写入交接清单的字符。") from exc


def parse(data, binary):
    try:
        stream = "xlsx:" + base64.b64encode(data).decode() if binary else data.decode("utf-8-sig")
    except UnicodeError as exc:
        raise ValidationError("请选 UTF-8 CSV 或 XLSX。") from exc
    checksum, head, body = read(stream, MAX, 3)
    ensure(head == COLUMNS, "请沿用原交接清单列名。")
    out = {}
    for i, line in body:
        ensure(len(line) in (2, 3) and line[0] and line[1], f"请检查第 {i} 行标识。")
        key, name = line[:2]
        ensure(key not in out, f"第 {i} 行重复字段。")
        out[key] = [name, line[2] if len(line) == 3 else ""]
    return out

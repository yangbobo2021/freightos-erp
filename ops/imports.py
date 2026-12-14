# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Review CSV and XLSX master data before an atomic, append-only import."""

import csv
import hashlib
import io
from datetime import datetime

from django.core import signing
from django.db.models.functions import Lower
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .access import DESK, SALES, Scoped, require
from .directory.parties import CustomerSerializer
from .files import limited, open_sheet
from .localization import english, error_fields
from .localization import message as localized
from .models import Customer
from .tables import LIMIT, blank_table, save_rows

SALT = "portfold.sheet.preview"
COLUMNS = {
    "name": "名称",
    "contact": "联系人",
    "email": "电子邮箱",
    "phone": "电话",
    "address": "地址",
    "terms_days": "账期（天）",
    "notes": "备注",
    "active": "启用",
    "country": "国家或地区代码",
    "phone_country": "电话地区代码",
    "registration": "登记号",
    "local_name": "本地名称",
    "locale": "语言偏好",
}
REQUIRED = {"name"}


def category(request, kind):
    if kind not in ("customers", "rates"):
        raise ValidationError("请选择客户或运价。")
    require(request, SALES if kind == "rates" else DESK)
    return kind


def template(kind, en, flavor=""):
    if kind == "rates":
        from .ratefiles.books import template as price_template

        return price_template(en, flavor)
    return blank_table(kind, en, COLUMNS, REQUIRED)


def read_cells(filename, data):
    if filename.lower().endswith(".csv"):
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("gb18030")
        yield from csv.reader(io.StringIO(text, newline=""), strict=True)
    elif filename.lower().endswith(".xlsx"):
        book = open_sheet(data, data_only=False)
        try:
            if len(book.worksheets) != 1:
                raise ValidationError("请使用单个工作表。")
            sheet = book.worksheets[0]
            if (sheet.max_column or 0) > 32 or (sheet.max_row or 0) > LIMIT + 1:
                raise ValidationError("最多 1000 条、32 列，请清除表外单元格。")
            for row in sheet.iter_rows(max_col=32, max_row=LIMIT + 1):
                if any(c.data_type in ("f", "e") for c in row):
                    raise ValidationError("请将公式粘贴为值，并移除单元格错误。")
                yield [
                    c.value.date().isoformat() if isinstance(c.value, datetime) else c.value
                    for c in row
                ]
        finally:
            book.close()
    else:
        raise ValidationError("请上传单表 XLSX 或 CSV。")


def read_table(filename, data, keys, required):
    aliases = {v: k for k, v in keys.items()} | {k: k for k in keys}
    headers = []
    rows = []
    try:
        for n, row in enumerate(read_cells(filename, data), 1):
            cells = [str(x).strip() if x is not None else "" for x in row]
            while cells and not cells[-1]:
                cells.pop()
            if n > LIMIT + 1:
                raise ValidationError("请分批导入，每批不超过 1000 条记录。")
            if n == 1:
                headers = [aliases.get(cell.lower()) for cell in cells]
                if (
                    None in headers
                    or len(set(headers)) != len(headers)
                    or not required.issubset(headers)
                ):
                    raise ValidationError("表头缺失、重复或无法识别，请使用模板第一行。")
                continue
            if not cells:
                continue
            if len(cells) > len(headers):
                raise ValidationError(localized("第 {0} 行存在没有列名的数据。", n))
            payload = {k: v for k, v in zip(headers, cells, strict=False) if v}
            if "active" in payload:
                payload["active"] = {
                    "是": "true",
                    "否": "false",
                    "启用": "true",
                    "停用": "false",
                }.get(payload["active"], payload["active"])
            rows.append((n, payload))
    except ValidationError:
        raise
    except Exception as error:
        raise ValidationError("无法解析表格，请检查格式和编码。") from error
    if not rows:
        raise ValidationError("没有可导入的记录。")
    return rows


def customers(request, blob, filename):
    rows = read_table(filename, blob, COLUMNS, REQUIRED)
    existing = (
        Customer.objects.filter(workspace=request.workspace)
        .annotate(lower_name=Lower("name"))
        .filter(lower_name__in=[row.get("name", "").lower() for _, row in rows])
        .values_list("name", flat=True)
    )
    seen = {name.casefold() for name in existing}
    clean = []
    issues = []
    for n, row in rows:
        form = CustomerSerializer(data=row, context={"request": request, "sheet": True})
        if not form.is_valid():
            labels = {} if english() else COLUMNS
            message = " · ".join(
                f"{labels.get(k, k)} {v[0]}" for k, v in error_fields(form.errors).items()
            )
            issues.append({"row": n, "message": message})
            continue
        values = form.validated_data
        key = values["name"].casefold()
        if key in seen:
            issues.append({"row": n, "message": localized("与现有数据或本文件早前记录重复。")})
            continue
        seen.add(key)
        clean.append((n, values))
    return clean, issues


def proof(request, kind, blob):
    return [request.member.pk, request.workspace.pk, kind, hashlib.sha256(blob).hexdigest()]


class SheetPreview(Scoped, APIView):
    readonly_post = True
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "intake"

    def post(self, request):
        kind = category(request, request.data.get("kind"))
        file = request.FILES.get("file")
        if not file:
            raise ValidationError("请选择文件。")
        blob = limited(file)
        if kind == "rates":
            from .ratefiles.service import preview

            return preview(request, file.name, blob)
        rows, issues = customers(request, blob, file.name)
        return Response(
            {
                "count": len(rows) + len(issues),
                "invalid": len(issues),
                "unverified_phones": [
                    n
                    for n, values in rows
                    if values.get("phone") and not values.get("international")
                ],
                "errors": issues,
                "sample": [{"row": n, "values": row} for n, row in rows[:15]],
                "ticket": signing.dumps(proof(request, kind, blob), salt=SALT)
                if not issues
                else "",
            }
        )


class Imports(Scoped, APIView):
    write_roles = DESK

    def get(self, request):
        return template(
            category(request, request.query_params.get("kind")),
            request.query_params.get("lang") == "en",
            request.query_params.get("template", ""),
        )

    def post(self, request):
        kind = category(request, request.data.get("kind"))
        file = request.FILES.get("file")
        if not file:
            raise ValidationError("请选择文件。")
        blob = limited(file)
        if kind == "rates":
            from .ratefiles.service import confirm

            return confirm(request, file.name, blob)
        claim = proof(request, kind, blob)
        try:
            preview = signing.loads(request.data.get("ticket", ""), salt=SALT, max_age=1800)
        except signing.BadSignature as error:
            raise ValidationError("预览凭据无效或已过期，请重新预览。") from error
        if claim != preview:
            raise ValidationError("文件或工作空间已变化，请重新预览。")
        rows, issues = customers(request, blob, file.name)
        if issues:
            raise ValidationError("数据已变化，请重新预览，未写入任何行。")
        batch, _ = save_rows(request, kind, rows, claim[-1])
        return Response({"created": len(rows), "batch": batch.pk}, status=201)

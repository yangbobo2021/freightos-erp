# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Public units are tied to the field, never inferred by a language model."""

from datetime import date, datetime
from decimal import Decimal

from django.db import models

from .catalogue import BY_MODEL, permitted_fields
from .indicators import available

LABELS = {
    "id": "机构内记录标识|Record ID",
    "version": "记录版本|Record revision",
    "created_at": "建档时间|Created",
    "updated_at": "最近修改时间|Last updated",
    "number": "业务编号|Record number",
    "name": "客户名称|Registered name",
    "local_name": "本地名称|Local name",
    "country": "国家或地区|Country or region",
    "registration": "登记号|Registration",
    "contact": "联系人|Contact",
    "email": "邮箱|Email",
    "phone": "电话|Phone",
    "address": "地址|Address",
    "terms_days": "客户账期|Credit term",
    "active": "在用|Active",
    "parent": "上级公司|Parent",
    "duplicate_of": "合并至|Merged into",
    "subject": "委托主题|Subject",
    "sender": "发件人|Sender",
    "customer": "客户|Customer",
    "body": "原文|Original text",
    "fields": "业务字段|Business fields",
    "state": "业务状态|Status",
    "edition": "内容版次|Edition",
    "source_hash": "原文指纹|Source digest",
    "source_name": "原件名|Original file name",
    "reviewed_at": "复核时间|Reviewed",
    "reviewed_by": "复核人|Checked by",
    "mode": "运输方式|Mode",
    "direction": "业务方向|Direction",
    "origin": "起运地|Origin",
    "destination": "目的地|Destination",
    "category": "货类|Cargo profile",
    "equipment": "设备或装运方式|Equipment or service",
    "quantity": "运输单元数|Transport units",
    "weight": "毛重|Gross weight",
    "volume": "体积|Volume",
    "goods": "品名|Commodity",
    "ready_on": "备妥日期|Cargo ready",
    "enquiry": "委托|Enquiry",
    "predecessor": "前次报价|Prior quote",
    "carrier": "承运人|Carrier",
    "basis": "计费基础|Rating basis",
    "currency": "币种|Currency",
    "buy": "采购单价|Buy rate",
    "sell": "销售单价|Sell rate",
    "valid_until": "有效期末日|Valid through",
    "approval_note": "审批意见|Review note",
    "approved_at": "审批时间|Reviewed at",
    "approved_by": "审批人|Reviewed by",
    "acceptance": "成交依据|Acceptance",
    "accepted_at": "成交时间|Accepted at",
    "enquiry_edition": "报价依据的委托版次|Quoted enquiry edition",
    "surcharges": "附加费|Surcharges",
    "notes": "备注|Notes",
    "stage": "运输阶段|Shipment stage",
    "customer_name": "建票客户名称|Customer on file",
    "quote": "报价|Quote",
    "consol": "集运|Consolidation",
    "owner": "负责人|Owner",
    "hbl": "分单号|House reference",
    "booking": "订舱号|Booking reference",
    "reference": "业务凭据号|Reference",
    "shipper": "发货人|Shipper",
    "consignee": "收货人|Consignee",
    "packages": "包装件数|Packages",
    "incoterm": "贸易条款|Incoterm",
    "direct": "直接委托|Direct job",
    "requested_on": "客户要求日期|Requested date",
    "accepted_due": "承诺日期|Promised date",
    "vessel": "船名或航班|Vessel or flight",
    "voyage": "航次或班次|Voyage or service",
    "mbl": "主单号|Master reference",
    "etd": "预计离港日|Estimated departure",
    "eta": "预计到港日|Estimated arrival",
    "cutoff": "截单日|Cut-off",
    "file": "空运档案|Air file",
    "pieces": "件数|Pieces",
    "request_ref": "舱位申请号|Space request",
    "confirmation": "承运确认|Carrier confirmation",
    "applied_at": "申请时间|Requested at",
    "answered_at": "回复时间|Reply time",
    "review": "需复核|Needs review",
    "reason": "处理依据|Reason",
    "partner": "合作方|Partner",
    "service": "服务|Service",
    "slots": "舱位数|Slots",
    "service_ref": "订舱参考号|Booking request",
    "revision": "申请版次|Request revision",
    "carrier_ref": "承运参考号|Carrier reference",
    "response": "回执|Response",
    "responded_at": "回执时间|Response time",
    "shipment": "单票|Shipment",
    "origin_document": "来源单证|Source document",
    "sku": "货号|SKU",
    "hs_code": "商品编码|HS code",
    "package_type": "包装种类|Packaging",
    "net": "净重|Net weight",
    "lot": "批次|Lot",
    "serial": "序号|Serial",
    "value": "货值|Goods value",
    "temp_min": "最低温度|Minimum temperature",
    "temp_max": "最高温度|Maximum temperature",
    "marks": "唛头|Marks",
    "void_reason": "作废原因|Void reason",
    "code": "箱号|Container ID",
    "seal": "封号|Seal",
    "returned": "已还箱|Returned",
    "sequence": "段序|Sequence",
    "depart_at": "计划发运|Planned departure",
    "arrive_at": "计划到达|Planned arrival",
    "departed_at": "实际发运|Actual departure",
    "arrived_at": "实际到达|Actual arrival",
    "dispatch_evidence": "发运凭据|Dispatch proof",
    "arrival_evidence": "到达凭据|Arrival proof",
    "filename": "文件名|File name",
    "kind": "单证种类|Document type",
    "mime": "媒体类型|Media type",
    "checksum": "内容指纹|Content hash",
    "method": "识别方式|Reading method",
    "text": "提取原文|Extracted text",
    "archived_reason": "归档原因|Archive reason",
    "service_customer": "服务客户|Service customer",
    "item": "费目|Charge item",
    "cost_stage": "费用发生环节|Charge stage",
    "party": "结算方|Counterparty",
    "amount": "原币金额|Original amount",
    "invoice": "账单或发票号|Invoice reference",
    "due_on": "到期日|Due date",
    "pass_through": "代收代付|Pass-through",
    "issue_on": "账单日期|Issue date",
    "preparer": "制单人|Prepared by",
    "reviewer": "审核人|Reviewer",
    "submitted_at": "送审时间|Submitted at",
    "paid_on": "资金日期|Payment date",
    "actor": "经办人|Operator",
    "charge": "费用|Charge",
    "remittance": "收付款|Remittance",
    "reversed_reason": "冲销原因|Reason reversed",
    "title": "任务名称|Task title",
    "worked_on": "办理日|Work date",
    "assisted": "使用助手|Assistant used",
    "minutes": "人工分钟|Human minutes",
    "process": "工作环节|Process",
    "entry": "用时记录|Effort entry",
    "revision_note": "变更依据|Change basis",
    "target_at": "任务目标时间|Target time",
    "priority": "优先级|Priority",
    "completed_at": "完成时间|Completed at",
    "resolution": "处理结果|Resolution",
    "source": "任务来源|Task source",
}

UNITS = {
    "volume": "m³",
    "weight": "kg",
    "net": "kg",
    "quantity": "unit",
    "pieces": "piece",
    "packages": "package",
    "slots": "slot",
    "temp_min": "°C",
    "temp_max": "°C",
    "currency": "ISO 4217",
    "amount": "currency",
    "value": "currency",
    "buy": "currency/basis",
    "sell": "currency/basis",
    "terms_days": "day",
    "country": "ISO 3166-1 alpha-2",
    "checksum": "SHA-256",
    "source_hash": "SHA-256",
}


def typed(field):
    if field.is_relation or field.primary_key:
        return "reference"
    for cls, code in (
        (models.DateTimeField, "instant"),
        (models.DateField, "date"),
        (models.DecimalField, "decimal"),
        (models.BooleanField, "boolean"),
        (models.IntegerField, "integer"),
        (models.JSONField, "json"),
    ):
        if isinstance(field, cls):
            return code
    return "text"


def label(subject, key):
    if key == "direction" and subject.key in ("charges", "bills", "remittances"):
        return "应收或应付|Receivable or payable"
    if key == "country" and subject.key == "cargo":
        return "原产地|Country of origin"
    return LABELS[key]


def definition(subject, key, field):
    kind = typed(field)
    relation = BY_MODEL.get(field.related_model)
    options = tuple(str(k) for k, _ in field.flatchoices) if field.choices else ()
    if key == "state":
        options = tuple(subject.states.split())
    return dict(
        key=key,
        title=label(subject, key).split("|"),
        type=kind,
        unit="charge.currency"
        if subject.key == "payments" and key == "amount"
        else UNITS.get(key, ""),
        time={"instant": "workspace", "date": "calendar"}.get(kind, ""),
        relation=relation.key
        if relation
        else field.related_model._meta.model_name
        if field.is_relation
        else None,
        choices=options,
        source=subject.resource + "." + key,
    )


def describe(subject, role):
    return dict(
        key=subject.key,
        family=subject.family or subject.resource,
        route=subject.route,
        title=subject.title.split("|"),
        proof=subject.proof.split("|"),
        identity=subject.identity,
        fields=[definition(subject, k, f) for k, f in permitted_fields(subject, role).items()],
        computed=[item.public(subject) for item in available(subject, role).values()],
    )


def scalar(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    return value


def snapshot(obj, fields):
    return {key: scalar(getattr(obj, f.attname)) for key, f in fields.items()}

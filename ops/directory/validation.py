# SPDX-FileCopyrightText: 2026 yangbobo2021
import re
import unicodedata

import phonenumbers
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..models import Customer
from ..regions import COUNTRY_CODES, TIME_ZONES, master_data

PARTIES = {
    "customer": "客户|Customer",
    "shipper": "发货人|Shipper",
    "consignee": "收货人|Consignee",
    "notify": "通知方|Notify party",
    "carrier": "承运商|Carrier",
    "agent": "代理|Agent",
    "broker": "报关行|Customs broker",
    "vendor": "供应商|Supplier",
    "payer": "付款方|Payer",
    "payee": "收款方|Payee",
}
USES = {
    "office": "办公|Office",
    "pickup": "提货|Collection",
    "delivery": "送货|Delivery",
    "invoice": "账单|Billing",
    "documents": "寄单|Documents",
    "handover": "交接|Handover",
}


def normalized(value):
    return unicodedata.normalize("NFKC", str(value or "")).strip().casefold()


def compact(value):
    return "".join(ch for ch in normalized(value) if ch.isalnum())


def names(values, field):
    if any(not compact(k) for k in values) or len({normalized(k) for k in values}) != len(values):
        raise ValidationError({field: "请核对名称内容并移除重复项。"})
    return values


def international(phone, country):
    raw = unicodedata.normalize("NFKC", phone or "").strip()
    if not raw:
        return ""
    if not country and not raw.startswith("+"):
        # Legacy free-form office contacts need explicit region selection to interpret a local number.
        return ""
    if country and country not in COUNTRY_CODES:
        raise ValidationError({"phone_country": "请核对电话地区。"})
    try:
        number = phonenumbers.parse(raw, country or None)
    except phonenumbers.NumberParseException:
        raise ValidationError({"phone": "请核对区号和电话号码。"}) from None
    if not phonenumbers.is_valid_number(number) or number.extension or re.search(r"[a-zA-Z]", raw):
        raise ValidationError({"phone": "请使用带区号的有效电话格式，将分机信息填写在备注中。"})
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)


def contact(attrs, read, *, legacy=False):
    for field in ("country", "phone_country"):
        code = read(field)
        if code and code not in COUNTRY_CODES:
            raise ValidationError({field: "请核对国家或地区代码。"})
    country = read("phone_country") or read("country")
    if "phone_country" in attrs or "phone" in attrs or "country" in attrs:
        try:
            attrs["international"] = international(read("phone"), country)
        except ValidationError:
            if country or not legacy:
                raise
            attrs["international"] = ""
    return attrs


def zone(country, tz):
    zones = master_data()["countries"][country]["zones"]
    if tz not in TIME_ZONES or zones and tz not in zones:
        raise ValidationError({"time_zone": "请选择所在国家或地区的时区。"})


def hierarchy(org, parent):
    if not parent:
        return
    if not parent.active or parent.duplicate_of_id:
        raise ValidationError({"parent": "上级单位已停用。"})
    if not org:
        return
    if org.workspace_id != parent.workspace_id:
        raise ValidationError({"parent": "上级单位应属于本公司。"})
    ids = {org.pk}
    node = parent
    while node:
        if node.pk in ids:
            raise ValidationError({"parent": "上级关系不能形成循环。"})
        ids.add(node.pk)
        node = (
            Customer.objects.filter(workspace_id=org.workspace_id, pk=node.parent_id)
            .only("id", "parent_id")
            .first()
            if node.parent_id
            else None
        )


class Identifiers(serializers.Serializer):
    name = serializers.CharField(max_length=160, allow_blank=True, default="")
    local_name = serializers.CharField(max_length=160, allow_blank=True, default="")
    aliases = serializers.ListField(
        child=serializers.CharField(max_length=160), max_length=20, default=list
    )
    phone = serializers.CharField(max_length=48, allow_blank=True, default="")
    international = serializers.CharField(max_length=48, allow_blank=True, default="")
    phone_country = serializers.CharField(max_length=2, allow_blank=True, default="")
    country = serializers.CharField(max_length=2, allow_blank=True, default="")
    email = serializers.CharField(max_length=254, allow_blank=True, default="")
    address = serializers.CharField(max_length=300, allow_blank=True, default="")
    registration = serializers.CharField(max_length=90, allow_blank=True, default="")

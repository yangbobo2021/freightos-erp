# SPDX-FileCopyrightText: 2026 yangbobo2021
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..access import DESK
from ..measurement import check_temperature
from ..records import EditRecords, RecordSerializer
from ..regions import COUNTRY_CODES
from .models import CargoProfile, DirectorySite
from .validation import USES, contact, zone


class SiteSerializer(RecordSerializer):
    uses = serializers.MultipleChoiceField(choices=USES, allow_empty=False)
    party_name = serializers.CharField(source="party.name", read_only=True)

    class Meta(RecordSerializer.Meta):
        model = DirectorySite

    def validate(self, attrs):
        def read(key):
            return self.value(attrs, key)

        party = read("party")
        if self.instance and party.pk != self.instance.party_id:
            raise ValidationError({"party": "网点不能转移至其他单位。"})
        if read("active") and not party.active:
            raise ValidationError({"party": "该单位已停用。"})
        contact(attrs, read)
        code = read("country")
        place = read("place")
        if place and place[:2] != code:
            raise ValidationError({"place": "地点国家前缀与地址不符。"})
        zone(code, read("time_zone"))
        if "uses" in attrs:
            attrs["uses"] = sorted(attrs["uses"])
        return attrs


class Sites(EditRecords):
    write_roles = DESK
    prefix = "ST"
    queryset = DirectorySite.objects.select_related("party")
    serializer_class = SiteSerializer

    def perform_update(self, serializer):
        from ..dispatches.service import DispatchNotice, refresh

        super().perform_update(serializer)
        refresh(self.request, DispatchNotice.objects.filter(editions__site=serializer.instance))

    filters = {"party": "party_id", "active": "active", "country": "country", "place": "place"}
    search_fields = (
        "label",
        "number",
        "place",
        "address",
        "postal",
        "city",
        "contact",
        "party__name",
        "email",
        "phone",
        "international",
    )

    def filter_queryset(self, query):
        query = super().filter_queryset(query)
        if not self.detail and self.request.query_params.get("active") == "true":
            return query.filter(party__active=True)
        return query


class ProductSerializer(RecordSerializer):
    customer_name = serializers.CharField(source="customer.name", read_only=True, default="")

    class Meta(RecordSerializer.Meta):
        model = CargoProfile

    def validate(self, attrs):
        def read(key):
            return self.value(attrs, key)

        party = read("customer")
        if self.instance and self.instance.customer_id != getattr(party, "pk", None):
            raise ValidationError({"customer": "货品归属不能转移。"})
        if read("active") and party and not party.active:
            raise ValidationError({"customer": "所属客户已停用。"})
        if read("country") and read("country") not in COUNTRY_CODES:
            raise ValidationError({"country": "原产地代码无效。"})
        dims = [read(k) for k in ("length_cm", "width_cm", "height_cm")]
        if any(d is not None for d in dims) and not all(d and d > 0 for d in dims):
            raise ValidationError({"length_cm": "单件尺寸应提供完整的正数长宽高。"})
        a, b = read("temp_min"), read("temp_max")
        check_temperature(a, b)
        if (a is not None or b is not None) and (a is None or b is None or a > b):
            raise ValidationError({"temp_min": "请成对提供有序温度上下限。"})
        return attrs


class Products(EditRecords):
    write_roles = DESK
    prefix = "GD"
    queryset = CargoProfile.objects.select_related("customer")
    serializer_class = ProductSerializer
    filters = {
        "active": "active",
        "customer": "customer_id",
        "country": "country",
        "category": "category",
    }
    search_fields = ("number", "sku", "goods", "translation", "hs_code", "customer__name")

# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db.models import Q
from rest_framework import mixins, serializers, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination

from . import product
from .access import Scoped, check_version, next_number, positive_id, record_event
from .airports import airport_code
from .models import Membership, Record, Stage
from .movement import UNITS
from .regions import COUNTRY_CODES
from .report_read import consistent_read


def text_input(request, key, limit=300, required=True):
    field = serializers.CharField(max_length=limit, allow_blank=not required)
    return field.run_validation(request.data.get(key, ""))


def ensure_open(shipment):
    if shipment.stage in Stage.terminal():
        raise ValidationError("该票已结束，不能修改。")


class ScopedKey(serializers.PrimaryKeyRelatedField):
    """Never resolve a foreign key against an unrestricted table."""

    def get_queryset(self):
        query = super().get_queryset().filter(workspace=self.context["request"].workspace)
        if query.model == Membership:
            query = query.filter(
                active=True, role__in=product.roles(self.context["request"].workspace)
            )
        return query

    def to_internal_value(self, data):
        return super().to_internal_value(positive_id(data))


class RecordSerializer(serializers.ModelSerializer):
    serializer_related_field = ScopedKey

    class Meta:
        exclude = ("workspace",)
        read_only_fields = ("version", "number", "created_at", "updated_at")
        # Uniqueness includes the request workspace, enforced by database constraints.
        validators = []

    def to_internal_value(self, data):
        if hasattr(data, "copy") and hasattr(data, "get"):
            data = data.copy()
            for key in (
                "origin",
                "destination",
                "mbl",
                "hbl",
                "code",
                "currency",
                "equipment",
                "incoterm",
                "country",
                "phone_country",
                "place",
                "hs_code",
            ):
                if isinstance(data.get(key), str):
                    data[key] = data[key].strip().upper()
            if data.get("mode", getattr(self.instance, "mode", None)) == "air":
                for key in ("origin", "destination"):
                    if isinstance(data.get(key), str) and len(data[key]) == 3:
                        data[key] = airport_code(data[key])
        return super().to_internal_value(data)

    def validate(self, attrs):
        fields = self.Meta.model
        if hasattr(fields, "origin") and self.value(attrs, "origin") == self.value(
            attrs, "destination"
        ):
            raise ValidationError({"destination": "起运地和目的地必须不同。"})
        if hasattr(fields, "origin"):
            start, end = self.value(attrs, "origin"), self.value(attrs, "destination")
            for key, value in (("origin", start), ("destination", end)):
                if value[:2] not in COUNTRY_CODES:
                    raise ValidationError({key: "地点代码前两位应为有效国家或地区代码。"})
            if (
                hasattr(fields, "direction")
                and self.value(attrs, "direction") == "domestic"
                and start[:2] != end[:2]
            ):
                raise ValidationError({"destination": "境内业务请使用同一国家或地区的地点。"})
        if hasattr(fields, "mode") and hasattr(fields, "equipment"):
            if self.value(attrs, "equipment") not in UNITS[self.value(attrs, "mode")]:
                raise ValidationError({"equipment": "运输方式与装载单元不匹配。"})
        return attrs

    def value(self, attrs, key):
        if key in attrs:
            return attrs[key]
        if self.instance is not None:
            return getattr(self.instance, key, None)
        field = self.Meta.model._meta.get_field(key)
        return field.get_default() if field.has_default() else None


class Pagination(PageNumberPagination):
    page_size = 30
    page_size_query_param = "limit"
    max_page_size = 150


class ReadRecords(Scoped, viewsets.ReadOnlyModelViewSet):
    pagination_class = Pagination
    lookup_value_regex = "[0-9]{1,18}"
    search_fields = ()
    filters = {}
    order = ("-id",)

    def get_queryset(self):
        return self.queryset.filter(workspace=self.request.workspace).order_by(*self.order)

    def filter_queryset(self, query):
        if self.detail:
            return query
        params = self.request.query_params
        term = params.get("q", "").strip()[:120]
        if term and self.search_fields:
            condition = Q()
            for name in self.search_fields:
                condition |= Q(**{name + "__icontains": term})
            query = query.filter(condition)
        for param, key in self.filters.items():
            raw = params.get(param)
            if raw:
                if key.endswith("_id") or key in ("pk", "target"):
                    raw = positive_id(raw)
                if key in ("active", "completed_at__isnull", "returned"):
                    raw = serializers.BooleanField().run_validation(raw)
                query = query.filter(**{key: raw})
        return query

    def get_object(self):
        obj = super().get_object()
        if self.mutating and isinstance(obj, Record):
            check_version(self.request, obj)
        return obj

    @consistent_read
    def retrieve(self, request, *args, **kwargs):
        from .ownership.read import annotate

        response = super().retrieve(request, *args, **kwargs)
        if self.queryset is not None:
            annotate(request, self.queryset.model, [response.data])
        return response

    @consistent_read
    def list(self, request, *args, **kwargs):
        from .ownership.read import annotate

        response = super().list(request, *args, **kwargs)
        if self.queryset is not None and self.queryset.model._meta.model_name in (
            "shipment",
            "task",
        ):
            rows = response.data
            annotate(
                request,
                self.queryset.model,
                rows if isinstance(rows, list) else rows.get("results", []),
            )
        return response

    def saved(self, obj):
        from rest_framework.response import Response

        fresh = self.get_queryset().get(pk=obj.pk)
        return Response(self.get_serializer(fresh).data)


class CreateRecords(mixins.CreateModelMixin, ReadRecords):
    prefix = ""

    def perform_create(self, serializer):
        kwargs = {"workspace": self.request.workspace}
        if self.prefix:
            kwargs["number"] = next_number(self.request.workspace, self.prefix)
        obj = serializer.save(**kwargs)
        record_event(self.request, obj, "create", getattr(obj, "code", ""))


class EditRecords(mixins.UpdateModelMixin, CreateRecords):
    http_method_names = ["get", "post", "patch", "head", "options"]

    def perform_update(self, serializer):
        obj = serializer.instance
        before = self.get_serializer(obj).data
        obj = serializer.save(version=obj.version + 1)
        after = self.get_serializer(obj).data
        delta = {
            k: [before.get(k), after.get(k)]
            for k in serializer.validated_data
            if before.get(k) != after.get(k)
        }
        record_event(self.request, obj, "update", getattr(obj, "code", ""), fields=delta)

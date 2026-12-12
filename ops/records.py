# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db.models import Q
from rest_framework import mixins, serializers, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination

from .access import Scoped, check_version, next_number, positive_id, record_event
from .models import Membership, Record, Stage


def text_input(request, key, limit=300, required=True):
    field = serializers.CharField(max_length=limit, allow_blank=not required)
    return field.run_validation(request.data.get(key, ""))


def ensure_open(shipment):
    if shipment.stage in (Stage.CLOSED, Stage.CANCELLED):
        raise ValidationError("该票已结束，不能修改。")


class ScopedKey(serializers.PrimaryKeyRelatedField):
    """Never resolve a foreign key against an unrestricted table."""

    def get_queryset(self):
        query = super().get_queryset().filter(workspace=self.context["request"].workspace)
        if query.model == Membership:
            query = query.filter(active=True)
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
            ):
                if isinstance(data.get(key), str):
                    data[key] = data[key].strip().upper()
        return super().to_internal_value(data)

    def validate(self, attrs):
        fields = self.Meta.model
        if hasattr(fields, "origin") and self.value(attrs, "origin") == self.value(
            attrs, "destination"
        ):
            raise ValidationError({"destination": "起运港和目的港必须不同。"})
        return attrs

    def value(self, attrs, key):
        return attrs.get(key, getattr(self.instance, key, None))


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

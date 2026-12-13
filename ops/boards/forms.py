# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Explicit action contracts shared between the application, OpenAPI export and console."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Q
from django.utils.dateparse import parse_datetime
from django.utils.timezone import is_aware
from rest_framework import serializers as s
from rest_framework.exceptions import ValidationError

from ..access import positive_id
from ..localization import english
from ..localization import message as localized


def pair(value):
    if isinstance(value, (tuple, list)):
        return list(value)
    zh, _, en = value.partition("|")
    return [zh, en or zh]


def search(query, keys, term):
    if term and keys:
        match = Q()
        for field in keys:
            match |= Q(**{field + "__icontains": term})
        return query.filter(match).distinct()
    return query


@dataclass(frozen=True)
class Lookup:
    model: type
    fields: tuple
    label: object
    limit: object = None

    def query(self, req, obj):
        query = self.model.objects.filter(workspace=req.workspace)
        if self.limit is not None:
            query = (
                self.limit(query, req, obj) if callable(self.limit) else query.filter(**self.limit)
            )
        return query

    def options(self, req, obj):
        query = self.query(req, obj)
        term = req.query_params.get("q", "").strip()[:140]
        target = req.query_params.get("id")
        if target:
            query = query.filter(pk=positive_id(target))
        else:
            query = search(query, self.fields, term)
        return [{"id": r.pk, "text": str(self.label(r))} for r in query.order_by("-id")[:32]]


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: str = "text"
    required: bool = True
    default: object = None
    limit: int = 120
    lo: object = None
    hi: object = None
    places: int = 3
    options: object = None
    lookup: Lookup | None = None
    children: tuple = ()
    hint: str = ""
    readonly: bool = False
    scanner: bool = False
    template: tuple = ()
    station: str = ""

    def public(self):
        data = {
            "name": self.key,
            "label": pair(self.label),
            "kind": self.kind,
            "required": self.required,
            "default": self.default,
        }
        if self.station:
            data["station"] = self.station
        if self.template:
            data["template"] = [pair(v) for v in self.template]
        if self.scanner:
            data["scanner"] = True
        if self.scanner or self.kind in (
            "text",
            "area",
            "airport",
            "location",
            "csv",
            "xml",
            "edi",
            "sheet",
            "signature",
            "photo",
        ):
            data["maxLength"] = self.limit
        if self.kind in ("int", "decimal", "lines"):
            data.update(min=self.lo, max=self.hi, places=self.places)
        if self.options is not None:
            data["options"] = [[str(k), pair(label)] for k, label in self.options.items()]
        if self.kind == "lines":
            data["fields"] = [v.public() for v in self.children]
        if self.hint:
            data["hint"] = pair(self.hint)
        if self.readonly:
            data["readonly"] = True
        return data

    def validate(self, req, obj, raw):
        if raw is None or raw == "":
            if self.required:
                if english():
                    raise ValidationError("This field is required.")
                raise ValidationError(localized("请填写{0}。", pair(self.label)[0]))
            return (
                ""
                if self.kind
                in ("text", "area", "select", "airport", "location", "code", "signature", "photo")
                else None
            )
        if self.kind in ("csv", "xml", "edi", "sheet"):
            if not isinstance(raw, str) or len(raw.encode("utf-8")) > self.limit:
                if self.kind == "sheet":
                    raise ValidationError("文件过大，请缩小批次。")
                raise ValidationError(
                    localized("请使用不大于 {0} 字节的 UTF-8 {1}。", self.limit, self.kind.upper())
                )
            return raw
        if self.kind == "lines":
            if not isinstance(raw, list) or not self.lo <= len(raw) <= self.hi:
                raise ValidationError(localized("请提供 {0} 到 {1} 行。", self.lo, self.hi))
            result = []
            for i, line in enumerate(raw, 1):
                try:
                    result.append(validate(self.children, req, obj, line))
                except ValidationError as error:
                    raise ValidationError({f"第 {i} 行": error.detail}) from error
            return result
        if self.lookup:
            result = self.lookup.query(req, obj).filter(pk=positive_id(raw)).first()
            if result is None:
                raise ValidationError("当前公司中没有符合条件的记录。")
            return result
        if self.kind == "int":
            field = s.IntegerField(min_value=self.lo, max_value=self.hi)
        elif self.kind == "decimal":
            # Reject JSON floating point edge cases and retain fixed-point decimals.
            field = s.DecimalField(
                max_digits=14 + self.places,
                decimal_places=self.places,
                min_value=Decimal(str(self.lo)) if self.lo is not None else None,
                max_value=Decimal(str(self.hi)) if self.hi is not None else None,
            )
        elif self.kind == "date":
            value = s.DateField().run_validation(raw)
            if not 1900 <= value.year <= 9998:
                raise ValidationError("日期超出范围。")
            return value
        elif self.kind == "instant":
            try:
                instant = parse_datetime(raw) if isinstance(raw, str) else None
            except (ValueError, OverflowError):
                instant = None
            if instant is None or not is_aware(instant) or not 1900 <= instant.year <= 9998:
                raise ValidationError("请提供完整时间及 UTC 偏移。")
            return instant
        elif self.kind == "bool":
            field = s.BooleanField()
        elif self.kind == "select":
            field = s.ChoiceField(choices=[str(k) for k in self.options])
        elif self.kind == "airport":
            from ..airports import airports

            code = s.CharField(max_length=5).run_validation(raw).strip().upper()
            entry = airports().get(code[-3:])
            if not entry or code not in (entry["code"], entry["iata"]):
                raise ValidationError("请选择有效的三字机场代码。")
            return entry["code"]
        elif self.kind == "location":
            from ..models import PORT
            from ..regions import COUNTRY_CODES

            code = s.CharField(max_length=5).run_validation(raw).upper()
            if code[:2] not in COUNTRY_CODES:
                raise ValidationError("请提供有效的国家地区代码。")
            return s.CharField(validators=[PORT]).run_validation(code)
        elif self.kind == "code":
            return (
                s.CharField(max_length=self.limit, allow_blank=not self.required)
                .run_validation(raw)
                .upper()
            )
        else:
            field = s.CharField(max_length=self.limit, allow_blank=not self.required)
        return field.run_validation(raw)


def validate(fields, req, obj, payload):
    if not isinstance(payload, dict):
        raise ValidationError("请提供字段对象。")
    unexpected = set(payload) - {f.key for f in fields}
    if unexpected:
        raise ValidationError("提交内容包含不支持的字段。")
    errors = {}
    result = {}
    for f in fields:
        try:
            result[f.key] = f.validate(req, obj, payload.get(f.key, f.default))
        except ValidationError as exc:
            errors[pair(f.label)[1 if english() else 0]] = exc.detail
    if errors:
        raise ValidationError(errors)
    return result


def scan(key, label, limit=180, required=True, **kw):
    return Field(key, label, limit=limit, required=required, scanner=True, **kw)


def text(key, label, limit=120, required=True, **kw):
    return Field(key, label, limit=limit, required=required, **kw)


def code(key, label, limit=40, required=True, **kw):
    return Field(key, label, "code", limit=limit, required=required, **kw)


def area(key, label, limit=1000, required=False, **kw):
    return Field(key, label, "area", limit=limit, required=required, **kw)


def proof(label="操作依据|Evidence", key="evidence", limit=300):
    return area(key, label, limit, required=True)


def count(key, label, lo=1, hi=100000000, **kw):
    return Field(key, label, "int", lo=lo, hi=hi, places=0, **kw)


def number(key, label, lo="0.001", hi="9999999999.999", places=3, **kw):
    return Field(key, label, "decimal", lo=lo, hi=hi, places=places, **kw)


def flag(key, label, default=False, **kw):
    return Field(key, label, "bool", default=default, **kw)


def day(key, label, required=True, **kw):
    return Field(key, label, "date", required=required, **kw)


def instant(key, label, required=True, **kw):
    return Field(key, label, "instant", required=required, **kw)


def choice(key, label, options, **kw):
    return Field(key, label, "select", options=options, **kw)


def ref(key, label, lookup, required=True, **kw):
    return Field(key, label, "ref", lookup=lookup, required=required, **kw)


def airport(key, label, **kw):
    return Field(key, label, "airport", limit=5, **kw)


def location(key, label, **kw):
    return Field(key, label, "location", limit=5, **kw)


def lines(key, label, children, lo=1, hi=100, **kw):
    return Field(
        key,
        label,
        "lines",
        lo=lo,
        hi=hi,
        children=tuple(children),
        default=kw.pop("default", []),
        **kw,
    )


def csvfile(key, label, limit=2_000_000, **kw):
    return Field(key, label, "csv", limit=limit, **kw)


def xmlfile(key, label, limit=4_000_000, **kw):
    return Field(key, label, "xml", limit=limit, **kw)


def edifile(key, label, limit=1_000_000, **kw):
    return Field(key, label, "edi", limit=limit, **kw)


def sheetfile(key, label, limit=2_000_000, **kw):
    return Field(key, label, "sheet", limit=limit, **kw)

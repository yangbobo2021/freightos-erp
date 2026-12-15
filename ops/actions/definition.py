# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Expose contracts without accepting a route, Python name or query from input."""

from dataclasses import dataclass

from rest_framework import serializers as s
from rest_framework.exceptions import ValidationError

from ..semantics.fields import LABELS


@dataclass(frozen=True)
class Action:
    kind: str
    verb: str
    title: str
    roles: tuple
    condition: str
    approval: str = "confirm"
    correction: str = ""
    form: object = None
    creates: bool = False
    board: bool = False

    @property
    def code(self):
        return self.kind + "." + self.verb

    def public(self):
        return dict(
            code=self.code,
            kind=self.kind,
            verb=self.verb,
            title=self.title.split("|"),
            roles=self.roles,
            prerequisite=self.condition.split("|"),
            approval=self.approval,
            correction=self.correction or None,
            target=not self.creates,
            version=not self.creates,
            board=self.board,
            confirmation=True,
        )


def check_keys(data, keys):
    if not isinstance(data, dict) or data.keys() - set(keys):
        raise ValidationError("请检查动作参数，存在未声明的字段。")


def schema(fields, partial=False):
    out = []
    for key, field in fields.items():
        if field.read_only:
            continue
        choices = field.choices if isinstance(field, s.ChoiceField) else None
        kind = "text"
        children = None
        if isinstance(field, s.ListSerializer):
            children = schema(field.child.fields)
            kind = "lines"
        elif isinstance(field, s.Serializer):
            children = schema(field.fields)
            kind = "group"
        else:
            for cls, value in [
                (s.PrimaryKeyRelatedField, "reference"),
                (s.DateField, "date"),
                (s.DateTimeField, "instant"),
                (s.BooleanField, "boolean"),
                (s.IntegerField, "integer"),
                (s.DecimalField, "decimal"),
                (s.ChoiceField, "choice"),
                (s.ListField, "list"),
                (s.JSONField, "json"),
                (s.DictField, "json"),
            ]:
                if isinstance(field, cls):
                    kind = value
                    break
        title = LABELS.get(key, key.replace("_", " ").capitalize())
        meta = dict(
            key=key,
            type=kind,
            required=field.required and not partial,
            title=title.split("|") if "|" in title else [title, title],
            nullable=field.allow_null,
        )
        if choices is not None:
            meta["choices"] = list(choices)
        if children is not None:
            meta["fields"] = children
        for prop in ("max_length", "min_length", "min_value", "max_value", "decimal_places"):
            value = getattr(field, prop, None)
            if value is not None:
                meta[prop] = str(value)
        out.append(meta)
    return out


def check_shape(data, description):
    keys = {field["key"]: field for field in description}
    check_keys(data, keys)
    for k, v in data.items():
        field = keys[k]
        if field.get("fields") and isinstance(v, list):
            for row in v:
                check_shape(row, field["fields"])
        elif field.get("fields") and isinstance(v, dict):
            check_shape(v, field["fields"])

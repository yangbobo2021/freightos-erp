# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A shared, device-independent description of the work in progress."""

import json
import re

from rest_framework import serializers as s
from rest_framework.exceptions import ValidationError

from ..actions.definition import check_keys
from .references import normalize

NAME = re.compile(r"^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,95}$")
PRIVATE = re.compile(
    r"password|credential|csrf|cookie|secret|authorization|token|api_key|^__|^constructor$|^prototype$",
    re.I,
)


class Draft(s.Serializer):
    question = s.CharField(allow_blank=True, required=False, max_length=4000, trim_whitespace=False)
    note = s.CharField(allow_blank=True, required=False, max_length=12000, trim_whitespace=False)
    action = s.CharField(max_length=96, required=False)
    target = s.IntegerField(min_value=1, max_value=2**63 - 1, required=False, allow_null=True)
    version = s.IntegerField(min_value=1, max_value=2**31 - 1, required=False, allow_null=True)
    arguments = s.DictField(required=False)
    purpose = s.CharField(max_length=600, required=False, allow_blank=True)


class Bookmark(s.Serializer):
    uid = s.RegexField(r"^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$")
    version = s.IntegerField(min_value=1, max_value=2**31 - 1)
    snapshot = s.IntegerField(min_value=1, max_value=2**31 - 1, required=False)


class View(s.Serializer):
    destination = s.RegexField(r"^[A-Za-z0-9_.-]+$", max_length=120, required=False)
    library = Bookmark(required=False)
    route = s.RegexField(
        r"^/(?:[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*)?/?$", max_length=240, required=False
    )
    kind = s.RegexField(NAME, required=False)
    filters = s.DictField(required=False)
    columns = s.ListField(child=s.RegexField(NAME), max_length=64, required=False)
    sort = s.ListField(child=s.RegexField(r"^-?[a-zA-Z0-9_.]{1,96}$"), max_length=8, required=False)
    group = s.ListField(child=s.RegexField(NAME), max_length=6, required=False)
    selected = s.ListField(max_length=100, required=False)
    visible = s.ListField(max_length=100, required=False)
    highlight = s.ListField(max_length=100, required=False)
    evidence = s.ListField(max_length=100, required=False)
    layout = s.ChoiceField(choices=["table", "cards", "chart", "record"], required=False)
    definition = s.DictField(required=False)


class Work(s.Serializer):
    title = s.CharField(max_length=160, required=False)
    scope = s.ChoiceField(choices=["global", "view", "record", "task"], required=False)
    view = s.DictField(required=False)
    draft = s.DictField(required=False)
    steps = s.ListField(child=s.CharField(max_length=160), max_length=30, required=False)
    step = s.IntegerField(min_value=0, max_value=30, required=False)
    state = s.ChoiceField(choices=["active", "done"], required=False)


def inspect(node, depth=0):
    if depth > 12:
        raise ValidationError("请简化任务的输入内容。")
    if isinstance(node, dict):
        for key, v in node.items():
            if not NAME.fullmatch(key) or PRIVATE.search(key):
                raise ValidationError("任务中不支持这些字段。")
            inspect(v, depth + 1)
    if isinstance(node, list):
        for v in node:
            inspect(v, depth + 1)


def valid(form, data):
    check_keys(data, form.fields)
    inspect(data)
    if len(json.dumps(data, ensure_ascii=False)) > 120000:
        raise ValidationError("请简化任务的输入内容。")
    return form.run_validation(data)


def checked(values, thread=None):
    data = valid(Work(), values)
    if "view" in data:
        view = data["view"] = valid(View(), data["view"])
        if "library" in data["view"]:
            check_keys(values["view"]["library"], Bookmark().fields)
        if view.get("route", "").startswith("//"):
            raise ValidationError("任务中不支持这些字段。")
        for field in ("selected", "highlight", "evidence", "visible"):
            if field in view:
                view[field] = normalize(view[field])
    if "draft" in data:
        data["draft"] = valid(Draft(), data["draft"])
    steps = data.get("steps", thread.steps if thread else [])
    step = data.get("step", thread.step if thread else 0)
    if step > len(steps):
        raise ValidationError("请核对当前步骤和任务计划。")
    view = data.get("view", thread.view if thread else {})
    if data.get("scope", thread.scope if thread else "global") == "record" and not view.get(
        "selected"
    ):
        raise ValidationError("对象对话须指定业务记录。")
    return data


def selected(view):
    return normalize(
        [ref for field in ("selected", "highlight", "evidence") for ref in view.get(field, [])]
    )

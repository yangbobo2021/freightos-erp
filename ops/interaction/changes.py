# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Interpret a finite list of view operations. Nothing here can post business records."""

from copy import deepcopy

from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError

from ..access import Conflict, positive_id
from ..actions.definition import check_keys, check_shape
from ..application.subjects import current, query_for, subject_for
from ..dialogue import references, schema
from ..explore.library import guard
from ..explore.service import Query
from ..semantics.catalogue import SUBJECTS
from . import opening
from .directory import by_key

LISTS = {"select": "selected", "highlight": "highlight", "evidence": "evidence"}
NO_LIST = {"payments", "cargo", "legs"}


def unsupported():
    return ValidationError("视图中有无法识别的条件，请检查后重试。")


def page(request, kind):
    if not isinstance(kind, str):
        raise unsupported()
    if kind in ("home", "reports", "studio", "decisions"):
        return dict(route=by_key(request, "analytics" if kind == "reports" else kind).path)
    spec = subject_for(request, kind)
    key = "analysis." + kind if kind in NO_LIST else spec.route.replace("/", ".")
    return dict(route=by_key(request, key).path, kind=kind)


def targets(request, view, change):
    if "records" in change:
        check_keys(change, ("op", "records"))
        return references.normalize(change["records"])
    if "position" in change:
        check_keys(change, ("op", "position"))
        i = positive_id(change["position"]) - 1
        visible = view.get("visible", [])
        if i >= len(visible):
            raise ValidationError("当前位置没有可选的记录。")
        return [visible[i]]
    if "number" in change:
        check_keys(change, ("op", "number", "kind"))
        spec = subject_for(request, change.get("kind", view.get("kind")))
        value = change["number"]
        if not isinstance(value, str) or not value or spec.identity == "id":
            raise unsupported()
        entry = get_object_or_404(query_for(request, spec), **{spec.identity + "__iexact": value})
        return [dict(kind=spec.key, id=entry.pk, version=entry.version)]
    check_keys(change, ("op",))
    if not view.get("selected"):
        raise ValidationError("请先选中一条业务记录。")
    return view["selected"]


def display(request, view, op, value):
    spec = subject_for(request, view.get("kind"))
    guard(request, view, live=True)
    if op in ("filter", "reset"):
        changes = {} if op == "reset" else deepcopy(view.get("filters", {}))
        if not isinstance(value, dict):
            raise unsupported()
        for k, v in value.items():
            if isinstance(v, (list, dict)):
                raise unsupported()
            if v is None or v == "":
                changes.pop(k, None)
            else:
                changes[k] = v
        view["filters"] = changes
        if op == "reset":
            view["definition"] = {
                k: v for k, v in view.get("definition", {}).items() if k not in ("where", "as_of")
            }
    elif op in ("sort", "group", "columns", "add", "remove"):
        if not isinstance(value, list) or any(not isinstance(key, str) for key in value):
            raise unsupported()
        if op in ("add", "remove"):
            old = view.get("columns") or [spec.identity]
            value = (
                list(dict.fromkeys([*old, *value]))
                if op == "add"
                else [k for k in old if k not in value]
            )
            op = "columns"
        if op == "columns" and not value:
            raise ValidationError("请保留至少一列。")
        view[op] = value
    elif op == "layout":
        view["layout"] = value
    elif op in ("where", "metrics", "chart", "as_of", "calculations", "valuation"):
        definition = view.setdefault("definition", {})
        if value is None:
            definition.pop(op, None)
        else:
            definition[op] = value
        if op == "chart" and value:
            view["layout"] = "chart"
    elif op == "mark":
        if value not in ("exceptions", "none"):
            raise unsupported()
        view["definition"] = {**view.get("definition", {}), "mark": value}
    else:
        raise unsupported()
    view.pop("visible", None)
    view.pop("destination", None)
    view["route"] = "/explore"


def prepare(request, view, draft, change, contract):
    check_keys(change, ("op", "action", "arguments", "purpose", "target", "version", "append"))
    action = change.get("action", draft.get("action"))
    append = change.get("append", False)
    if (
        not isinstance(action, str)
        or not isinstance(append, bool)
        or append
        and action != draft.get("action")
    ):
        raise unsupported()
    if draft.get("action") and not append:
        raise ValidationError("已有操作草稿，请先核对并完成或移除，再开始另一项操作。")
    target = change.get("target", draft.get("target") if append else None)
    if append and target != draft.get("target"):
        raise unsupported()
    if target is not None:
        target = positive_id(target)
    form = contract(request, action, target)
    observed = change.get("version", draft.get("version") if append else None)
    if observed is not None and positive_id(observed) != form["current"]:
        raise Conflict()
    supplied = change.get("arguments", {})
    check_shape(supplied, form["parameters"])
    args = {**(draft.get("arguments", {}) if append else {}), **supplied}
    check_shape(args, form["parameters"])
    before = {}
    kind = form["kind"]
    if target and kind in SUBJECTS:
        before = current(request, kind, target)["values"]
    delta = [
        dict(key=k, before=before.get(k), known=k in before, after=v)
        for k, v in args.items()
        if k not in before or before[k] != v
    ]
    result = {k: v for k, v in draft.items() if k == "note"}
    result.update(
        action=action,
        arguments=args,
        target=target,
        version=form["current"],
        purpose=change.get("purpose", draft.get("purpose", "") if append else ""),
    )
    return result, dict(contract=form, diff=delta)


def apply(request, view, draft, operations, contract):
    state = deepcopy(schema.checked({"view": view, "draft": draft}))
    view = state["view"]
    if not isinstance(operations, list) or not 1 <= len(operations) <= 20:
        raise unsupported()
    result = {"level": 1, "operations": operations}
    for change in operations:
        if not isinstance(change, dict) or not isinstance(op := change.get("op"), str):
            raise unsupported()
        if op == "open" and "view" in change:
            # A named destination is an atomic operation. Never drop an extra condition.
            check_keys(change, ("op", "view"))
            if len(operations) != 1:
                raise unsupported()
            view = state["view"] = opening.resolve(request, change["view"], view)
        elif op == "open":
            check_keys(change, ("op", "kind"))
            view = state["view"] = page(request, change.get("kind"))
        elif op == "trail":
            check_keys(change, ("op", "files"))
            selected = view.get("selected", [])
            if len(selected) != 1 or selected[0]["kind"] != "shipments":
                raise ValidationError("请先选中一张单票，再回查凭据。")
            files = change.get("files", False)
            if not isinstance(files, bool):
                raise unsupported()
            view = state["view"] = dict(
                kind="shipments",
                route=f"/shipments/{selected[0]['id']}",
                selected=selected,
                filters={"tab": "proof", **({"files": "1"} if files else {})},
            )
        elif op == "query":
            check_keys(change, ("op", "value"))
            raw = change.get("value")
            query = Query(request, raw)
            guard(request, raw, live=True)
            view = state["view"] = {**query.view, "route": "/explore"}
            if raw.get("library"):
                view["library"] = raw["library"]
            result["level"] = 2
        elif op in LISTS:
            view[LISTS[op]] = targets(request, view, change)
        elif op == "fill":
            state["draft"], result["form"] = prepare(
                request, view, state["draft"], change, contract
            )
            result["level"] = 3
        elif op == "reset":
            check_keys(change, ("op",))
            display(request, view, op, {})
        else:
            check_keys(change, ("op", "value"))
            display(request, view, op, change.get("value"))
    state = schema.checked(state)
    if state["view"].get("route") == "/explore":
        Query(request, state["view"])
    references.grouped(request, schema.selected(state["view"]))
    result["view"] = state["view"]
    if "form" in result:
        result["draft"] = state["draft"]
    return result

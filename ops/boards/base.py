# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Board classes describe business actions. Domain models own the facts and invariants."""

from dataclasses import dataclass

from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

from .. import product
from ..access import (
    OPERATIONS,
    STAFF,
    Conflict,
    check_version,
    next_number,
    record_event,
    require,
    revise,
)
from ..models import Role
from .forms import pair, search, validate

INTERNAL = (*STAFF, Role.VIEWER, Role.AUDITOR)
BOARDS = {}


def register(board):
    if board.slug in BOARDS or not board.slug:
        raise RuntimeError(board.slug)
    BOARDS[board.slug] = board
    return board


def route(slug, pk=None):
    return "/work/" + slug + ("/" + str(pk) if pk else "")


def cell(value, href="", hint="", tone="", kind=""):
    return {"value": value, "to": href, "hint": hint, "tone": tone, "kind": kind}


def label(text, tone=""):
    return cell(pair(text), tone=tone)


def state(current, options):
    return label(options[current], current)


def link(obj, slug, field="number", hint=""):
    return cell(getattr(obj, field), route(slug, obj.pk), hint)


def external(obj, collection, field="number", hint=""):
    return cell(getattr(obj, field), f"/{collection}/{obj.pk}", hint)


def stamp(when):
    return cell(when, kind="time") if when else ""


def group(title, pairs):
    return {"title": pair(title), "facts": [[pair(k), v] for k, v in pairs]}


def table(title, columns, rows, empty=""):
    return {
        "title": pair(title),
        "columns": [pair(c) for c in columns],
        "rows": list(rows),
        "empty": pair(empty),
    }


def note(text, tone="info", to=""):
    return {"text": pair(text), "tone": tone, "to": to}


def page(*sections, notes=(), metrics=(), prints=(), extra=None):
    return {
        "sections": [s for s in sections if s],
        "notes": list(notes),
        "metrics": [[pair(k), v] for k, v in metrics],
        "prints": list(prints),
        "extra": extra or {},
    }


def option(title, explanation, values, sections=(), tag="", target=""):
    return {
        "title": pair(title),
        "why": pair(explanation),
        "values": values,
        "sections": list(sections),
        "tag": pair(tag),
        "target": target,
    }


def suggestions(command, options, info="", notes=()):
    return {
        "next": command,
        "options": list(options),
        "explanation": pair(info),
        "notes": list(notes),
    }


@dataclass(frozen=True)
class Command:
    code: str
    title: str
    fields: object
    method: str
    roles: object
    when: object
    create: bool
    preview: bool
    style: str
    help: str

    def available(self, board, obj):
        return (
            (obj is None) == self.create
            and board.req.member.role in (self.roles or board.write)
            and (self.when is None or self.when(obj))
        )

    def inputs(self, board, obj):
        if isinstance(self.fields, str):
            return getattr(board, self.fields)(obj)
        return self.fields

    def public(self):
        return {
            "code": self.code,
            "title": pair(self.title),
            "preview": self.preview,
            "style": self.style,
            "help": pair(self.help),
        }


def command(
    code, title, fields=(), *, roles=None, when=None, create=False, preview=False, style="", help=""
):
    def decorate(fn):
        fn.command = Command(
            code, title, fields, fn.__name__, roles, when, create, preview, style, help
        )
        return fn

    return decorate


class Board:
    module = ""
    slug = ""
    title = ""
    subtitle = ""
    noun = ""
    model = None
    read = INTERNAL
    write = OPERATIONS
    columns = ()
    search = ("number",)
    filters = {}
    order = ("-id",)
    states = None
    initial = None
    commands = {}
    select = ()
    prefetch = ()

    def __init_subclass__(cls):
        super().__init_subclass__()
        cls.commands = dict(cls.commands)
        for attr in cls.__dict__.values():
            if isinstance(getattr(attr, "command", None), Command):
                cls.commands[attr.command.code] = attr.command

    def __init__(self, request):
        self.req = request
        self.ws = request.workspace

    @classmethod
    def info(cls):
        return {
            "slug": cls.slug,
            "title": pair(cls.title),
            "noun": pair(cls.noun or cls.title),
            "module": cls.module,
            "subtitle": pair(cls.subtitle),
        }

    def visible(self, obj):
        # A required hidden input without a default can only come from a preview.
        def standalone(cmd):
            return isinstance(cmd.fields, str) or not any(
                field.required and field.readonly and field.default is None for field in cmd.fields
            )

        return [
            cmd.public()
            for cmd in self.commands.values()
            if standalone(cmd) and cmd.available(self, obj)
        ]

    def action(self, code, obj):
        cmd = self.commands.get(code)
        if not cmd or cmd.create != (obj is None):
            raise Http404
        require(self.req, cmd.roles or self.write)
        if not cmd.available(self, obj):
            raise ValidationError("当前状态不能执行此操作。")
        return cmd

    def query(self):
        q = self.model.objects.filter(workspace=self.ws)
        if self.select:
            q = q.select_related(*self.select)
        if self.prefetch:
            q = q.prefetch_related(*self.prefetch)
        return q

    def obj(self, pk):
        if pk == 0:
            return None
        if pk >= 2**63:
            raise Http404
        return get_object_or_404(self.query(), pk=pk)

    def results(self):
        params = self.req.query_params
        results = search(self.query(), self.search, params.get("q", "").strip()[:140])
        for key, field in self.filters.items():
            v = params.get(key)
            if v:
                if not isinstance(field, str) or field.endswith("_id") or field in ("pk", "id"):
                    v = serializers.IntegerField(min_value=1, max_value=2**63 - 1).run_validation(v)
                if isinstance(field, str):
                    results = results.filter(**{field: v})
                else:
                    from .related import linked

                    results = linked(results, field, v)
                if not isinstance(field, str) or "__" in field:
                    results = results.distinct()
        if self.states and params.get("state"):
            results = results.filter(
                state=serializers.ChoiceField(choices=list(self.states)).run_validation(
                    params["state"]
                )
            )
        return results.order_by(*self.order)

    def index(self):
        from .context import resolve_context

        limit = serializers.IntegerField(min_value=1, max_value=100).run_validation(
            self.req.query_params.get("limit", 35)
        )
        position = serializers.IntegerField(min_value=1, max_value=1000000).run_validation(
            self.req.query_params.get("page", 1)
        )
        start = limit * (position - 1)
        results = self.results()
        commands = self.visible(None)
        context = resolve_context(self, commands)
        return {
            **self.info(),
            "commands": commands,
            "context": context,
            "count": results.count(),
            "page": position,
            "limit": limit,
            "states": [[k, pair(v)] for k, v in (self.states or {}).items()],
            "columns": [pair(k) for k in self.columns],
            "rows": [
                {"id": r.pk, "version": r.version, "cells": self.row(r)}
                for r in results[start : start + limit]
            ],
            "overview": self.overview(results),
        }

    def overview(self, query):
        return page()

    def headline(self, obj):
        return getattr(obj, "number", "") or getattr(obj, "code", "") or str(obj.pk)

    def downloads(self, obj):
        return {}

    def download(self, obj, key):
        raise Http404

    def detail(self, obj):
        if obj is None:
            raise Http404
        return {
            **self.info(),
            "id": obj.pk,
            "version": obj.version,
            "heading": self.headline(obj),
            "state": state(obj.state, self.states) if self.states else None,
            "commands": self.visible(obj),
            "updated": obj.updated_at,
            "content": self.display(obj),
            "downloads": [
                {"key": key, "title": pair(title), "name": name}
                for key, (title, name) in self.downloads(obj).items()
            ],
        }

    def add(self, model, prefix="", /, **attrs):
        if prefix:
            attrs["number"] = next_number(self.ws, prefix)
        return model.objects.create(workspace=self.ws, **attrs)

    def perform(self, cmd, obj):
        if obj:
            check_version(self.req, obj)
        data = validate(cmd.inputs(self, obj), self.req, obj, self.req.data)
        old_version = obj.version if obj else None
        result = getattr(self, cmd.method)(obj, data)
        if cmd.preview:
            return {"preview": result}
        slug = self.slug
        target = result if result is not None else obj
        if isinstance(target, tuple):
            slug, target = target
        if obj and obj.version == old_version:
            # Other writes in this atomic operation may already have revised the parent.
            obj.refresh_from_db()
            if obj.version == old_version:
                revise(obj)
        if target is None or target.workspace_id != self.ws.pk:
            raise Conflict("记录不在本公司。")
        changed = obj or target
        proof = {"action": pair(cmd.title), "version": changed.version}
        for key in ("reason", "evidence", "reference"):
            if isinstance(data.get(key), str) and data[key]:
                proof[key] = data[key][:300]
        if obj and obj != target:
            proof["related"] = route(slug, target.pk)
        record_event(
            self.req,
            changed,
            cmd.code,
            self.headline(changed) if (obj or slug == self.slug) else "",
            **{"summary": proof},
        )
        return {
            "slug": slug,
            "id": target.pk,
            "version": target.version,
            "number": getattr(target, "number", "") or getattr(target, "code", ""),
            "link": route(slug, target.pk),
            "at": timezone.now(),
        }


def resolve(request, slug):
    board = BOARDS.get(slug)
    if not board or not product.permitted(request.workspace, board):
        raise Http404
    if request.member.role not in board.read:
        raise PermissionDenied("当前岗位无权查阅此业务。")
    return board(request)

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A bounded, typed query graph. Each branch is projected inside the active workspace."""

import re
from collections import defaultdict
from functools import partial

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..actions.definition import check_keys
from ..application.subjects import query_for, subject_for
from ..metrics.query import chunks
from ..semantics.catalogue import BY_MODEL, permitted_fields
from ..semantics.fields import definition
from ..semantics.indicators import MONEY, TRANSPORT, available
from . import sources
from .expressions import fold, instant, invalid, invert, predicate

PARENT = {"cargo": "shipment", "legs": "shipment", "payments": "charge"}
MARK = {
    "tasks": "priority completed_at late_days",
    "documents": "reviewed_by archived_reason",
    "charges": "late_days",
    "air-bookings": "review state",
}
BASE = {
    "from_country": ["origin"],
    "to_country": ["destination"],
    "late_days": ["due_on"],
}


def historical():
    return ValidationError("此条件没有可验证的历史口径，请移除它或切回实时查询。")


class Node:
    def __init__(self, req, kind, at=None, fx=None, depth=0):
        if depth > 3:
            raise invalid("relation")
        self.req = req
        self.subject = subject_for(req, kind)
        role = req.member.role
        self.fields = permitted_fields(self.subject, role)
        self.extra = available(self.subject, role)
        self.today = timezone.localdate(at)
        self.at = at
        self.fx = fx
        self.depth = depth
        self.mark = False
        self.keys = {"id", "version", self.subject.identity}
        if kind in PARENT:
            self.keys.add(PARENT[kind])
        self.derived = set()
        self.meta = {}
        self.joins = {}
        self.pre = []
        self.search_keys = []
        self.filters = []

    def field(self, key):
        if not isinstance(key, str) or not key or len(key) > 96:
            raise invalid("field")
        if key in self.meta:
            return self.meta[key]
        if "." in key:
            parent, child = key.split(".", 1)
            f = self.fields.get(parent)
            if not f or f.related_model not in BY_MODEL:
                raise invalid(key)
            self.field(parent)
            if parent not in self.joins:
                self.joins[parent] = Node(
                    self.req, BY_MODEL[f.related_model].key, self.at, self.fx, self.depth + 1
                )
            found = self.joins[parent].field(child)
            title = [
                p + " / " + q
                for p, q in zip(self.meta[parent]["title"], found["title"], strict=True)
            ]
            info = {**found, "key": key, "title": title}
        elif key in self.extra:
            if self.at and key in MONEY | TRANSPORT:
                raise historical()
            self.derived.add(key)
            self.keys.update(BASE.get(key, ()))
            if key in MONEY:
                self.keys.add("stage")
            if key == "late_days":
                self.keys.add("state" if self.subject.key == "charges" else "completed_at")
            info = self.extra[key].public(self.subject)
        elif key in self.fields:
            self.keys.add(key)
            info = definition(self.subject, key, self.fields[key])
        else:
            raise invalid(key)
        self.meta[key] = info
        return info

    def annotate(self):
        if self.at:
            raise historical()
        self.mark = True
        kind = self.subject.key
        for key in MARK.get(kind, "state" if "state" in self.fields else "").split():
            self.field(key)

    def search(self, text):
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 400:
            raise invalid("text")
        self.search_keys = [self.subject.identity, *sources.SEARCH[self.subject.key].split()]
        for k in self.search_keys:
            self.field(k)
        key = f"text{len(self.pre) + 1}"
        self.pre.append(partial(sources.search, key=key, word=text.strip().casefold()))
        return lambda row: row.test.get(key, False)

    def event(self, expr):
        name = "changed" if "changed" in expr else "event"
        check_keys(expr, (name,))
        params = expr[name]
        check_keys(params, ("from", "until", "field" if name == "changed" else "action"))
        action = params.get("action")
        change = params.get("field")
        if name == "changed":
            if not isinstance(change, str) or change not in self.fields:
                raise invalid("changed")
            self.field(change)
        elif not isinstance(action, str) or not re.fullmatch(r"[\w.:-]{1,60}", action):
            raise invalid("event")
        start = instant(params["from"]) if "from" in params else None
        end = instant(params["until"], True) if "until" in params else self.at
        if end and (self.at and end > self.at or start and end < start):
            raise invalid("until")
        key = f"{name}{len(self.pre) + 1}"
        self.pre.append(
            partial(sources.log, key=key, action=action, start=start, end=end, change=change)
        )
        return lambda row: row.test.get(key, False)

    def exists(self, expr, depth):
        check_keys(expr, ("related", "via", "where", "exists"))
        if self.at:
            raise historical()
        exists = expr.get("exists", True)
        other = Node(self.req, expr["related"], self.at, self.fx, self.depth + 1)
        options = [k for k, f in other.fields.items() if f.related_model is self.subject.model]
        via = expr.get("via", options[0] if len(options) == 1 else None)
        if not isinstance(exists, bool) or via not in options:
            raise invalid("via")
        other.field(via)
        if "where" in expr:
            other.filters.append(predicate(other, expr["where"], depth + 1))
        key = f"{other.subject.key}{len(self.pre) + 1}"

        def join(node, rows):
            states = defaultdict(list)
            for child in other.read(other.base().filter(**{via + "__in": rows})):
                row = rows[child.values[via]]
                value = child.test["match"]
                states[child.values[via]].append(value)
                if value is not False:
                    row.source(
                        other.subject.key,
                        child.values["id"],
                        child.values[other.subject.identity],
                        version=child.values.get("version"),
                    )
                    row.merge(child)
                    if value is None:
                        row.unknown.update(
                            {key + "." + name: v for name, v in child.unknown.items()}
                        )
            for pk, row in rows.items():
                row.test[key] = fold(states.get(pk, ()), True)

        self.pre.append(join)
        return lambda row: row.test[key] if exists else invert(row.test[key])

    def base(self):
        qs = query_for(self.req, self.subject).order_by("pk")
        if self.at:
            qs = qs.filter(created_at__lte=self.at)
        return qs

    def link(self, rows, root, child):
        pks = {row.values.get(root) for row in rows.values()} - {None}
        linked = {r.values["id"]: r for r in child.read(child.base().filter(pk__in=pks))}
        names = [(k, k[len(root) + 1 :]) for k in self.meta if k.startswith(root + ".")]
        for row in rows.values():
            pk = row.values.get(root)
            other = linked.get(pk)
            if other:
                row.source(
                    child.subject.key,
                    pk,
                    other.values.get(child.subject.identity),
                    version=other.values.get("version"),
                    revision=other.revision,
                )
                row.merge(other)
            for key, field in names:
                if other:
                    row.values[key] = other.values.get(field)
                    if field in other.unknown:
                        row.unknown[key] = other.unknown[field]
                elif pk or root in row.unknown:
                    row.unknown[key] = sources.RELATED

    def read(self, qs):
        stream = qs.values("id") if self.at else qs.values(*sorted(self.keys))
        for batch in chunks(stream.iterator(), size=350):
            if self.at:
                rows = sources.restore(self, [x["id"] for x in batch])
            else:
                rows = {x["id"]: sources.Row(x) for x in batch}
            sources.compute(self, rows)
            for root, child in self.joins.items():
                self.link(rows, root, child)
            for load in self.pre:
                load(self, rows)
            for row in rows.values():
                known = not self.at or row.revision
                row.test["match"] = (
                    fold((test(row) for test in self.filters), False) if known else None
                )
                yield row

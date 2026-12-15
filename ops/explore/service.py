# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One reproducible result for the browser, conversation, saved views and export."""

import hashlib
import json
from collections import Counter, defaultdict
from decimal import localcontext

from django.utils import timezone

from ..access import Conflict, positive_id
from ..actions.definition import check_keys
from ..dialogue import schema
from ..money import formatted
from ..semantics.fields import scalar
from . import concepts, measures
from .expressions import absent, instant, invalid, predicate
from .financial import valuation
from .graph import Node
from .sources import GAP

DEFAULTS = {
    "customers": "number name country terms_days",
    "inbox": "number subject sender state created_at",
    "quotes": "number mode origin destination carrier valid_until state",
    "shipments": "number customer_name mode origin destination stage weight opened_on",
    "consols": "number mode origin destination mbl carrier eta",
    "air-bookings": "number request_ref state pieces weight confirmation",
    "ocean-bookings": "number service_ref state carrier_ref slots",
    "cargo": "shipment.number goods packages weight volume",
    "containers": "code shipment.number seal returned",
    "legs": "shipment.number sequence mode origin destination arrive_at",
    "documents": "number shipment.number kind filename reviewed_by",
    "charges": "number shipment.number item cost_stage direction currency amount state",
    "bills": "number reference party currency direction state due_on",
    "remittances": "number reference party direction currency amount paid_on",
    "payments": "id charge.number amount charge.currency paid_on reference",
    "tasks": "number title shipment.number priority due_on completed_at",
}
SHAPE = ("kind", "columns", "filters", "sort", "group", "layout", "definition")
FEATURES = ("where", "metrics", "chart", "mark", "as_of", "valuation", "calculations", "concept")


def canonical(v):
    return json.dumps(
        v,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
        default=scalar,
    )


def strip(view):
    return {k: v for k, v in view.items() if k in SHAPE}


def distinct(lst):
    if len(lst) != len(set(lst)):
        raise invalid("duplicates")
    return lst


class Query:
    def __init__(self, request, raw):
        self.req = request
        view = self.view = strip(schema.checked(dict(view=raw))["view"])
        d = view.get("definition", {})
        check_keys(d, FEATURES)
        self.term = None
        locked = {}
        rules = {}
        if "concept" in d:
            self.term = concepts.resolve(request, d["concept"], view.get("kind"))
            locked = self.term.parameters
            rules = locked.get("definition", {})
            # Check the whole published projection, even if the caller has hidden columns.
            try:
                Query(request, locked)
            except concepts.HIDDEN as error:
                from rest_framework.exceptions import NotFound

                raise NotFound() from error
            if "valuation" in d or "as_of" in d:
                raise invalid("valuation/as_of")
        at = instant(d["as_of"], True) if "as_of" in d else None
        if at and (timezone.localdate(at) > timezone.localdate() or "valuation" in d):
            raise invalid("as_of")
        if d.get("chart", "bar") not in ("bar", "line", "donut") or d.get("mark", "none") not in (
            "none",
            "exceptions",
        ):
            raise invalid("chart/mark")
        kind = view.get("kind")
        node = self.root = Node(
            request,
            kind,
            at,
            valuation(request, rules.get("valuation") if self.term else d.get("valuation")),
        )
        calcs = d.get("calculations", [])
        if not isinstance(calcs, list) or len(calcs) > 12:
            raise invalid("calculations")
        for item in rules.get("calculations", []):
            measures.make(node, item)
        for item in calcs:
            measures.make(node, item)
        cols = distinct(view.get("columns") or DEFAULTS[kind].split())
        for key in cols[:]:
            info = node.field(key)
            if info["unit"] != "%":
                for unit in info.get("units", measures.keys(info)):
                    node.field(unit)
                    if unit not in cols:
                        cols.append(unit)
        if len(cols) > 64:
            raise invalid("columns")
        self.columns = cols
        self.sort = view.get("sort") or ["-id"]
        self.group = distinct(view.get("group", []))
        for f in [*distinct([k.removeprefix("-") for k in self.sort]), *self.group]:
            if node.field(f)["type"] == "json":
                raise invalid(f)
        for key, v in [*locked.get("filters", {}).items(), *view.get("filters", {}).items()]:
            if key == "q":
                node.filters.append(node.search(v))
            else:
                node.filters.append(predicate(node, dict(field=key, op="eq", value=v)))
        if "where" in rules:
            node.filters.append(predicate(node, rules["where"]))
        if "where" in d:
            node.filters.append(predicate(node, d["where"]))
        if d.get("mark") == "exceptions":
            node.annotate()
        metrics = measures.prepare(node, d.get("metrics", []))
        baseline = measures.prepare(node, rules.get("metrics", []))
        self.metrics = list({row[0]: row for row in [*baseline, *metrics]}.values())

    def display(self, key, values):
        value = values.get(key)
        meta = self.root.meta[key]
        if value is not None and meta["unit"] in measures.DYNAMIC and meta["type"] == "decimal":
            keys = meta.get("units", measures.keys(meta))
            if keys and values.get(keys[0]):
                return formatted(value, values[keys[0]])
        return scalar(value)

    def pack(self, row):
        node = self.root
        s = node.subject
        v = row.values
        number = v.get(s.identity)
        return dict(
            id=v["id"],
            number=str(number or v["id"]),
            kind=s.key,
            version=v.get("version"),
            path=s.path(v) if not node.at or row.revision else None,
            revision=row.revision,
            seal=row.digest,
            values={k: self.display(k, v) for k in self.columns},
            flagged=row.flagged,
            missing=row.unknown,
            sources=list(row.evidence.values()),
        )

    def run(self):
        node = self.root
        self.buckets = {True: [], None: []}
        total = 0
        proof = hashlib.sha256()

        def sign(x):
            proof.update(canonical(x).encode() + b"\n")

        self.basis = dict(
            workspace=self.req.workspace.pk,
            timezone=self.req.workspace.time_zone,
            day=str(node.today),
            at=scalar(node.at),
            valuation=node.fx.basis() if node.fx else None,
            role=self.req.member.role,
        )
        if self.term:
            self.basis["concept"] = dict(
                **concepts.label(self.term), parameters=self.term.parameters
            )
        sign([self.view, self.basis])
        groups = defaultdict(list)
        reasons = Counter()
        with localcontext() as ctx:
            ctx.prec = 64
            for row in node.read(node.base()):
                total += 1
                match = row.test["match"]
                if match is False:
                    sign([False, row.values["id"], row.values.get("version")])
                    continue
                self.buckets[match].append(row)
                if match is None:
                    reasons.update(set(row.unknown.values()) or {GAP})
                elif self.group:
                    groups[tuple(row.values.get(k) for k in self.group)].append(row)
                sign([match, self.pack(row), row.values])
            matches = self.buckets[True]
            unknown = self.buckets[None]
            self.result = dict(
                view=self.view,
                basis=self.basis,
                columns=self.columns,
                fields=list(node.meta.values()),
                counts=dict(
                    population=total,
                    matched=len(matches),
                    missing=len(unknown),
                    excluded=total - len(matches) - len(unknown),
                ),
                reasons=[dict(reason=k.split("|"), count=n) for k, n in sorted(reasons.items())],
                totals=measures.summary(matches, self.metrics),
                groups=[
                    dict(
                        values={k: scalar(v) for k, v in zip(self.group, group, strict=True)},
                        metrics=measures.summary(data, self.metrics),
                    )
                    for group, data in groups.items()
                ],
            )
        sign(self.result)
        self.result["digest"] = proof.hexdigest()
        for bucket in (matches, unknown):
            for name in reversed(self.sort):
                key = name.removeprefix("-")
                filled = []
                nulls = []
                for r in bucket:
                    (nulls if absent(r.values.get(key)) else filled).append(r)
                filled.sort(key=lambda row: row.values[key], reverse=name.startswith("-"))
                bucket[:] = filled + nulls
        return self

    def page(self, params):
        sample = params.get("sample", "matched")
        if sample not in ("matched", "missing"):
            raise invalid("sample")
        rows = self.buckets[True if sample == "matched" else None]
        page = positive_id(params.get("page", 1))
        limit = positive_id(params.get("limit", 25))
        if limit > 100:
            raise invalid("limit")
        if "digest" in params and params["digest"] != self.result["digest"]:
            raise Conflict()
        start = (page - 1) * limit
        return dict(
            **self.result,
            sample=sample,
            page=page,
            limit=limit,
            rows=[self.pack(row) for row in rows[start : start + limit]],
        )

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Single pass over the selected rows and matching baseline, including non-additive measures."""

import json
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256

from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..localization import message as localized
from .definitions import Totals
from .query import spans

VERSION = "operations/2"


def page(params, prefix="", limit=25):
    pos = serializers.IntegerField(min_value=1).run_validation(params.get(prefix + "page", 1))
    size = serializers.IntegerField(min_value=1, max_value=100).run_validation(
        params.get(prefix + "limit", limit)
    )
    return pos, size


def detail(row, spec):
    return dict(
        day=str(row.day),
        number=row.number,
        href=row.href,
        reference=row.ref,
        dimensions={k: dict(key=row.dims[k][0], label=row.dims[k][1]) for k in spec.dimensions},
        values={m.key: m.individual(row.values) for m in spec.measures},
        details=row.details,
    )


def supports(m, values, kind):
    x = m.value(values)
    if kind == "all":
        return True
    if kind == "absent":
        return x is None
    if x is None:
        return False
    if kind == "present":
        return True
    if m.mode == "distinct":
        x = len(x)
    if m.mode == "ratio":
        den = values.get(m.base)
        if not den:
            return False
        x = x if den > 0 else -x
    if kind == "positive":
        return x > 0
    if kind == "negative":
        return x < 0
    return x == 0


class Pair:
    __slots__ = ("period", "base", "label")

    def __init__(self, measure, label=""):
        self.period = Totals((measure,))
        self.base = Totals((measure,))
        self.label = label

    def add(self, values, prior):
        (self.base if prior else self.period).add(values)

    def data(self):
        return dict(
            current=self.period.stats[0].result(),
            previous=self.base.stats[0].result(),
            count=self.period.count,
            previous_count=self.base.count,
        )


def sorted_groups(groups, priority):
    def key(x):
        title = x["label"].casefold()
        if priority == "label":
            return (title, x["key"])
        if priority == "count":
            return (-x["count"], title, x["key"])
        n = x["current"]["value"]
        value = Decimal(n) if n is not None else Decimal(0)
        return (
            x["count"] == 0,
            n is None,
            value if priority == "low" else -value,
            -x["count"],
            title,
            x["key"],
        )

    return sorted((dict(key=k, label=v.label, **v.data()) for k, v in groups.items()), key=key)


def series(query):
    calendar = {}
    points = []
    for start, end in spans(query.start, query.end, query.grain):
        pair = Pair(query.metric)
        points.append((start, end, pair))
        for i in range((end - start).days + 1):
            on = start + timedelta(days=i)
            calendar[on] = (str(start), pair)
            calendar[on - query.duration] = (str(start), pair)
    return calendar, points


def options(facets, filters):
    result = {}
    for k, counts in facets.items():
        ordered = sorted(counts.items(), key=lambda x: (-x[1][1], x[1][0], x[0]))
        visible = ordered[:120]
        selected = filters.get(k)
        if selected and selected not in dict(visible):
            visible.append((selected, counts.get(selected, (selected, 0))))
        result[k] = dict(
            count=len(counts),
            choices=[dict(key=key, label=label, count=n) for key, (label, n) in visible],
        )
    return result


def evaluate(
    ws,
    query,
    params,
    *,
    all_rows=False,
    records=None,
    all_groups=False,
    on_current=None,
    on_selected=None,
    on_fact=None,
):
    spec = query.report
    page_no, limit = page(params)
    gpage, glimit = page(params, "group_", 15)
    if records is None:
        records = []
    all_totals = Totals(spec.measures)
    prev = Totals(spec.measures)
    # Without a drill-down every current source already contributes to the selection.
    entire = not query.segment and not query.slice and query.include == "all"
    selected = all_totals if entire else Totals(spec.measures)
    calendar, points = series(query)
    groups = {}
    menus = {k: {} for k in spec.dimensions}
    needle = query.q.casefold()
    scope = query.scope()
    selection = query.selection()
    identity = [
        VERSION,
        query.reader,
        ws.pk,
        ws.name,
        ws.time_zone,
        str(query.today),
        scope,
        selection,
    ]
    if query.concept:
        identity.append(query.concept["digest"])
    if query.money:
        identity.append(query.money.basis())
    missing = set()
    digest = sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode())
    for row in spec.rows(ws, query):
        gaps = query.money.take_missing() if query.money else ()
        if row.day not in calendar or not row.matches(needle):
            continue
        mismatches = [k for k, v in query.filters.items() if row.dims[k][0] != v]
        before = row.day < query.start
        relevant = not spec.snapshot or row.day == (
            query.start - timedelta(days=1) if before else query.end
        )
        if relevant and len(mismatches) <= 1:
            for k in mismatches or spec.dimensions:
                key, name = row.dims[k]
                menu = menus[k]
                if key not in menu:
                    menu[key] = [name, 0]
                menu[key][1] += int(not before)
        if mismatches:
            continue
        if gaps:
            missing.update(gaps)
            continue
        digest.update(
            json.dumps(
                (row.day, row.number, row.href, row.ref, row.dims, row.values, row.details),
                ensure_ascii=False,
                sort_keys=True,
                default=str,
            ).encode()
        )
        bucket, series_pair = calendar[row.day]
        series_pair.add(row.values, before)
        key, label = row.dims[query.group]
        if relevant:
            if key not in groups:
                groups[key] = Pair(query.metric, label)
            groups[key].add(row.values, before)
            (prev if before else all_totals).add(row.values)
            if on_fact is not None:
                on_fact(row, before)
        if before or (not relevant and not query.slice):
            continue
        if on_current is not None and relevant:
            on_current(row)
        if query.segment and query.segment != key:
            continue
        if query.slice and bucket != query.slice:
            continue
        if not entire:
            if not supports(query.metric, row.values, query.include):
                continue
            selected.add(row.values)
        if on_selected is not None:
            on_selected(row)
        if all_rows or (page_no - 1) * limit < selected.count <= page_no * limit:
            records.append(detail(row, spec))
    if missing:
        raise ValidationError(
            localized(
                "所选汇率表缺少 {0}，已停止合计。请更换汇率表或切回原币。",
                "、".join(sorted(missing)),
            )
        )
    ranking = sorted_groups(groups, query.sort)
    return dict(
        version=VERSION,
        **(dict(concept=query.concept) if query.concept else {}),
        finance=query.money.metadata() if query.money else None,
        office=ws.name,
        zone=ws.time_zone,
        today=str(query.today),
        scope=scope,
        selection=selection,
        previous_from=str(query.previous),
        previous_through=str(query.start - timedelta(days=1)),
        report=spec.metadata(),
        current=all_totals.summary(),
        previous=prev.summary(),
        selected=selected.summary(),
        facets=options(menus, query.filters),
        trend=[
            dict(
                start=str(a),
                end=str(b),
                previous_start=str(a - query.duration),
                previous_end=str(b - query.duration),
                **p.data(),
            )
            for a, b, p in points
        ],
        group_count=len(ranking),
        groups=ranking
        if all_rows or all_groups
        else ranking[(gpage - 1) * glimit : gpage * glimit],
        selected_label=groups[query.segment].label if query.segment in groups else None,
        results=records,
        digest=digest.hexdigest(),
    )

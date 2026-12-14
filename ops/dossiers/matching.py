# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Draft requests at the level of the goods named in the evidence."""

from collections import defaultdict

from ..boards.base import cell, label, table
from ..boards.forms import pair
from ..localization import english
from ..movement import REVIEWED, Category
from .common import ORIGIN, PURPOSES, cert_path

CONDITIONS = {Category.COLD, Category.MEDICAL}
BY_CARGO = {
    "declaration": {Category.HAZARDOUS},
    "condition": CONDITIONS,
    "regulated": REVIEWED - CONDITIONS - {Category.HAZARDOUS},
    "inspection": {Category.LIVE, Category.FRESH, Category.FOOD},
}


def cargo_kinds(job, goods):
    categories = {job.category, *(row.category for row in goods)}
    return [kind for kind, cases in BY_CARGO.items() if cases & categories]


def scopes(kind, goods):
    if kind in ORIGIN and goods:
        by_country = defaultdict(list)
        for row in goods:
            by_country[row.country].append(row)
        yield from sorted(by_country.items())
    elif kind in BY_CARGO:
        yield "", [row for row in goods if row.category in BY_CARGO[kind]]
    else:
        yield "", goods


def match_goods(kind, goods, references):
    """Only choose an unambiguous cover. Never promote one partial match to a full one."""
    by_line = defaultdict(list)
    for c in references:
        # One article can occur more than once across the legs of a single file.
        for key in {x["goods"]["pk"] for x in c.current_issue[0].items}:
            by_line[key].append(c)
    assigned = {}
    missing = not goods
    overlap = False
    rows = []
    for row in goods:
        matches = by_line[row.pk]
        missing |= not matches
        overlap |= len(matches) > 1
        assigned.update((x.pk, x) for x in matches)
        rows.append(
            [
                label(PURPOSES[kind]),
                row.sku or row.goods,
                row.lot or row.marks,
                row.country,
                cell(matches[0].number + " / " + matches[0].reference, cert_path(matches[0]))
                if len(matches) == 1
                else " · ".join(x.number + " / " + x.reference for x in matches) or "—",
                " · ".join(x.jurisdiction + " / " + x.scheme for x in matches) or "—",
                label(
                    "待收集|Missing"
                    if not matches
                    else "请核对重叠范围|Check overlap"
                    if len(matches) > 1
                    else "有依据|Covered"
                ),
            ]
        )
    result = list(assigned.values()) if not missing and not overlap else []
    state = (
        "范围重叠|Overlapping"
        if overlap
        else "未覆盖全部货项|Partial"
        if missing and assigned
        else "待收集|Missing"
        if missing
        else "逐项匹配|Matched by item"
    )
    return result, len(assigned), state, rows


class Recommendation:
    def __init__(self):
        self.items = []
        self.explanations = []
        self.detail = []
        self.checksums = set()

    def add(self, kind, country, goods, matches, *, certified):
        if certified:
            candidates = [c for c in matches if not country or c.country == country]
            chosen, count, state, detail = match_goods(kind, goods, candidates)
            self.detail.extend(detail)
        else:
            count = len(matches)
            chosen = matches if count == 1 else []
            state = (
                "唯一匹配|Single match"
                if chosen
                else "请选择|Choose"
                if matches
                else "待收集|Missing"
            )
        digests = [(x.document if certified else x).checksum for x in chosen]
        if len(digests) != len(set(digests)) or self.checksums.intersection(digests):
            chosen = []
            state = "原件重复，请核实|Duplicate original"
        else:
            self.checksums.update(digests)
        suffix = " · " + country if country else ""
        titles = [x + suffix for x in pair(PURPOSES[kind])]
        self.explanations.append(
            [label(titles), count, " · ".join(x.number for x in chosen), label(state)]
        )
        for number, doc in enumerate(chosen or [None], 1):
            name = titles[int(english())] + (f" · {number}" if len(chosen) > 1 else "")
            line = dict(kind=kind, name=name, copies=1, originals=0)
            if country:
                line["country"] = country
            if doc:
                line["certificate" if certified else "document"] = doc.pk
            self.items.append(line)

    def sections(self):
        yield table(
            "可用凭据|Available evidence",
            ["类别|Kind", "匹配数|Matches", "选中|Selected", "处理|Action"],
            self.explanations,
        )
        if self.detail:
            yield table(
                "证明与货项范围|Evidence by article",
                [
                    "证明|Certificate",
                    "货号或品名|SKU or goods",
                    "批次或唛头|Lot or marks",
                    "原产地|Origin",
                    "档案与证号|Files and references",
                    "使用地与规则|Jurisdiction and scheme",
                    "覆盖情况|Coverage",
                ],
                self.detail,
            )

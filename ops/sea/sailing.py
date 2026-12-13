# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reconcile explicitly labelled replacements with booked freight and active documents."""

import re
import unicodedata

from django.utils import timezone

from ..access import record_event
from ..boards.duties import request_action, resolve_action
from ..boards.freight import canonical_digest, ensure
from ..localization import message as localized
from .guards import on_master
from .instructions import PROTECTED, follow

FIELDS = {
    "vessel": (
        "船名",
        100,
        r"(?:(?:new|revised|replacement)\s+vessel(?:\s+name)?|(?:新|改配|变更后)船名)",
    ),
    "voyage": (
        "航次",
        40,
        r"(?:(?:new|revised|replacement)\s+voyage(?:\s+no\.?)?|(?:新|改配|变更后)航次)",
    ),
}
UNCERTAIN = re.compile(
    r"→|->|=>|(?:\s+(?:or|to)\s+)|[;=|:，,]|改为|变更为|待定|(?:\s+(?:ETD|ETA|Cut[- ]?off)\b)|\b(?:TBC|TBA|TBD)\b",
    re.I,
)


def name(text, key, manual=False):
    title, limit, _ = FIELDS[key]
    ensure(
        isinstance(text, str) and text.strip() and len(text.strip()) <= limit,
        localized("请核对新{0}及长度。", title),
    )
    value = text.strip()
    ensure(
        not any(unicodedata.category(c).startswith("C") for c in value),
        "船名或航次中包含不支持的字符。",
    )
    ensure(
        not UNCERTAIN.search(value) and (manual or " / " not in value),
        localized("新{0}含混，请单独填写确认后的{1}。", title, title),
    )
    return value


def replacements(c, source, manual):
    result = {}
    for key, (title, _, pattern) in FIELDS.items():
        if manual.get(key) not in ("", None):
            result[key] = name(manual[key], key, True)
            continue
        hits = set()
        for line in source.splitlines():
            match = re.match(r"^\s*" + pattern + r"\s*[:=]\s*(.*)$", line, re.I)
            if match:
                hits.add(name(match[1], key))
        ensure(len(hits) <= 1, localized("存在多个新{0}，请在人工核对栏确认。", title))
        if hits:
            result[key] = hits.pop()
    if result:
        ensure(
            c.mode in ("ocean", "river") or (c.mode == "multimodal" and on_master(c)),
            "此业务不能变更船名航次，请按所属运输方式处理。",
        )
    return {k: v for k, v in result.items() if getattr(c, k) != v}


def inspect(c, changes):
    if c.mode == "air":
        ensure(
            not c.airfiles.exclude(state="cancelled").exists(), "请在航空档案中核对实际航班调整。"
        )
    switch = bool(changes.keys() & FIELDS.keys())
    r = on_master(c)
    shown = {"booking": None, "papers": [], "reports": 0}
    bound = []
    if r:
        shown["booking"] = dict(id=r.pk, number=r.number, version=r.version, state=r.state)
        if switch:
            ensure(
                not r.units.filter(
                    state__in=("aboard", "landed", "out", "stripped", "returned")
                ).exists(),
                "已有实际装船记录，请保留原船名及航次。",
            )
            for b in r.bills.exclude(state="void").order_by("pk"):
                ensure(
                    b.state not in PROTECTED,
                    localized("{0} 已核稿或签发，请先核实收回核稿或作废改单凭据。", b.number),
                )
                shown["papers"].append(
                    dict(id=b.pk, number=b.number, version=b.version, state=b.state)
                )
            bound.append(list(r.units.order_by("pk").values_list("pk", "version")))
    if changes.keys() - {"cutoff"}:
        # Only counts are visible to operations. The full declarations remain with customs.
        filings = list(
            c.advance_reports.exclude(state="void")
            .order_by("pk")
            .values_list("pk", "version", "state")
        )
        shown["reports"] = len(filings)
        bound.append(filings)
    return shown, canonical_digest(bound)


def reconcile(req, c, changes):
    switch = bool(changes.keys() & FIELDS.keys())
    r = on_master(c)
    if r and switch:
        for b in r.bills.filter(state__in=("draft", "sent")).order_by("pk"):
            follow(req, b, "change", c.number + " · 集运船名航次变更")
            record_event(
                req, b, "sailing_revision", consol=c.number, edition=b.revision, changes=changes
            )
    if changes.keys() - {"cutoff"}:
        for report in c.advance_reports.exclude(state="void"):
            path = f"/work/advance-reports/{report.pk}"
            resolve_action(req, path, "advance", "变更后待复核")
            resolve_action(req, path, "advance-change", "新一版运输变更")
            request_action(
                req,
                path,
                "advance-change",
                f"复核运输变更后的舱单 · {report.number}",
                f"{c.number} · V{c.version}",
                due=min(timezone.localdate(), timezone.localdate(report.cutoff)),
            )
            record_event(
                req,
                report,
                "schedule_review",
                consol=c.number,
                edition=report.edition,
                changes=changes,
            )

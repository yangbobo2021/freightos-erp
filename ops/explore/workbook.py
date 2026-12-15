# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import datetime

from ..access import Conflict
from ..localization import english
from ..reportbook import export
from .service import canonical


def workbook(query, digest):
    data = query.result
    if data["digest"] != digest:
        raise Conflict()
    en = english()

    def t(zh, eng):
        return eng if en else zh

    def value(x):
        if isinstance(x, (dict, list)):
            return canonical(x)
        if isinstance(x, datetime):
            return x.isoformat()
        return x

    def rows(bucket):
        for row in bucket:
            v = row.values
            yield [
                v["id"],
                v.get("version"),
                row.revision,
                *[value(v.get(k)) for k in query.columns],
                " / ".join(
                    k + " " + reason.split("|")[int(en)] for k, reason in row.unknown.items()
                ),
            ]

    def summary():
        for group in [dict(values={}, metrics=data["totals"]), *data["groups"]]:
            for key, results in group["metrics"].items():
                for m in results:
                    yield [
                        canonical(group["values"]),
                        key,
                        m["value"],
                        m["unit"],
                        m["n"],
                        m["missing"],
                    ]

    caption = query.root.subject.title.split("|")[int(en)] + " · " + digest
    headers = [("ID", 16), (t("版本", "Version"), 12), (t("历史版次", "Revision"), 14)]
    for k in query.columns:
        f = query.root.meta[k]
        headers.append((f["title"][int(en)] + (" · " + f["unit"] if f["unit"] else ""), 24))
    headers.append((t("缺失依据", "Unavailable"), 44))
    return export(
        "forwarding-" + digest[:10],
        [
            (t("命中", "Matched"), caption, headers, rows(query.buckets[True])),
            (t("缺少依据", "Missing"), caption, headers, rows(query.buckets[None])),
            (
                t("汇总", "Summary"),
                caption,
                [(k, 23) for k in ("group", "metric", "value", "unit", "n", "missing")],
                summary(),
            ),
            (
                t("口径", "Definition"),
                caption,
                [("key", 23), ("value", 90)],
                [[k, canonical(data[k])] for k in ("counts", "view", "basis", "reasons")],
            ),
        ],
    )

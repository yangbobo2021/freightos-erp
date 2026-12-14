# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Management comparisons retain local calendars, denominators and source versions."""

from decimal import Decimal

from ..reportbook import export
from .workbook import PAIR, datum


def download(data, en):
    def t(label):
        zh, sep, eng = label.partition("|")
        return eng if en and sep else zh

    report = data["report"]
    args = data["scope"]
    metric = args["metric"]
    measures = {m["key"]: m for m in report["measures"]}
    caption = f"{t(report['title'])} · {args['from_on']} – {args['through']}"
    tables = []

    def tab(title, columns, rows):
        tables.append((t(title), caption, [(t(s), width) for s, width in columns], rows))

    def line(row, key):
        cur, prior = row["current"], row["previous"]
        now = cur["measures"][key]
        old = prior["measures"][key]
        delta = None
        if now["value"] is not None and old["value"] is not None:
            delta = Decimal(now["value"]) - Decimal(old["value"])
        cells = (*datum(now), *datum(old), cur["count"], prior["count"], delta)
        if row is data:
            return cells
        distance = row["vs_total"].get(key)
        return (*cells, Decimal(distance) if distance is not None else None)

    def information(m):
        return (t(m["title"]), t(m["unit"]))

    columns = [("指标|Measure", 32), ("单位|Unit", 15), *PAIR, ("变化或百分点|Change or pp", 21)]
    compare = [*columns, ("本期较整体差距或百分点|Current vs total, units or pp", 32)]
    details = [
        ("地区|Region", 14),
        ("机构代码|Office code", 18),
        ("机构|Office", 32),
        ("时区|Zone", 28),
    ]
    tab(
        "所选机构|Selected offices",
        columns,
        [(*information(m), *line(data, m["key"])) for m in measures.values()],
    )
    tab(
        "机构对比|Office comparison",
        [*details, *compare],
        [
            (w["country"], w["code"], w["name"], w["zone"], *information(m), *line(w, m["key"]))
            for w in data["offices"]
            for m in measures.values()
        ],
    )
    tab(
        "按地区|Regional comparison",
        [("地区|Region", 14), *compare],
        [
            (region["country"], *information(m), *line(region, m["key"]))
            for region in data["regions"]
            for m in measures.values()
        ],
    )
    basis = [
        ("分析指标|Selected measure", t(measures[metric]["title"])),
        ("报表说明|Definition", t(report["note"])),
        ("日期口径|Date basis", t(report["dates"][args["by"]])),
        ("本期|Current", args["from_on"] + " – " + args["through"]),
        ("上期|Previous", data["previous_from"] + " – " + data["previous_through"]),
        ("原币|Native currency", args.get("currency")),
        (
            "统计范围|Scope",
            t(
                "每处按当地日期，同票交接按各方作业分别统计。金额未换算，未做合并抵销。|Local dates. A handover counts at both offices. No currency conversion or inter-office eliminations."
            ),
        ),
        (
            "较整体|Vs total",
            t(
                "仅比率和平均数。各地本期值减去所选机构本期汇总值，百分比差异为百分点。|Rates and means only. Current value minus the corresponding overall figure for selected offices. Differences in rates are percentage points."
            ),
        ),
        ("核对时刻|As of", data["as_of"]),
        ("取数摘要|Digest", data["digest"]),
    ]
    for key, val in args.items():
        if key.startswith("f_"):
            basis.append((report["dimensions"][key[2:]], val))
    tab("核对依据|Basis", [("条件|Field", 32), ("内容|Value", 92)], [(t(k), v) for k, v in basis])
    tab(
        "各处来源|Sources",
        [
            *details,
            ("当地日|Local day", 16),
            ("另有原币|Other currencies", 25),
            ("报表取数摘要|Report digest", 70),
            ("机构编号|Office ID", 16),
            ("本期路径|Current path", 88),
            ("上期路径|Previous path", 88),
        ],
        [
            (
                w["country"],
                w["code"],
                w["name"],
                w["zone"],
                w["today"],
                ", ".join(w["other_currencies"]),
                w["digest"],
                str(w["id"]),
                w["to"],
                w["prior"],
            )
            for w in data["offices"]
        ],
    )
    return export(f"Offices-{report['key']}-{args['through']}", tables)

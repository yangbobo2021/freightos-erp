# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Rebuild the reader's operating dictionary directly from production report definitions."""

from pathlib import Path

from ops.access import COMMERCIAL
from ops.metrics.views import READERS, REPORTS
from ops.models import Role

TARGET = Path(__file__).resolve().parents[1] / "docs" / "measure-catalog.md"
METHODS = {
    "count": "按行计数",
    "distinct": "去重计数",
    "sum": "合计",
    "observed": "有记录才合计",
    "mean": "平均值",
    "rate": "满足条件的样本占比",
    "ratio": "合计后相除",
}


def pair(value):
    parts = value.split("|")
    if len(parts) != 2 or any(not s.strip() for s in parts):
        raise ValueError(f"Expected Chinese and English labels for {value!r}")
    return [s.strip() for s in parts]


def unique(keys, where):
    names = list(keys)
    if not names or not all(names) or len(set(names)) != len(names):
        raise ValueError(f"Missing or duplicate key in {where}")


def roles(report):
    return tuple(
        role for role in Role if role in READERS and report.available(role, role in COMMERCIAL)
    )


def unit(measure):
    if measure.mode in ("ratio", "rate") and measure.unit != "%":
        raise ValueError(f"{measure.key}: percentage unit missing")
    if not measure.unit:
        return "—"
    if measure.unit == "¤":
        return "报表币种"
    labels = pair(measure.unit) if "|" in measure.unit else [measure.unit]
    if any(len(x) > 12 or "\n" in x for x in labels):
        raise ValueError(f"{measure.key}: unexpected unit {measure.unit!r}. Check the note field.")
    return " / ".join(labels)


def validate(reports):
    unique([r.key for r in reports], "reports")
    for en in (0, 1):
        unique([pair(r.title)[en].casefold() for r in reports], "report titles")
    for r in reports:
        if not roles(r):
            raise ValueError("No reader for " + r.key)
        unique(r.dates, r.key)
        unique(r.dimensions, r.key)
        unique([m.key for m in r.measures], r.key)
        for en in (0, 1):
            unique([pair(m.title)[en].casefold() for m in r.measures], r.key + " titles")
        if r.group not in r.dimensions:
            raise ValueError("Unknown default group for " + r.key)
        meta = r.metadata()
        if meta["group"] not in r.dimensions or meta["metric"] not in {m.key for m in r.measures}:
            raise ValueError("Unknown default for " + r.key)
        for value in [r.note, *r.dates.values(), *meta["dimensions"].values()]:
            pair(value)
        for m in r.measures:
            if m.note:
                pair(m.note)
            unit(m)
            if m.mode not in METHODS or (m.mode == "ratio" and not m.base):
                raise ValueError(f"Unknown or incomplete aggregation: {r.key}.{m.key}")


def sizes(reports):
    return (
        len(reports),
        sum(len(r.measures) for r in reports),
        sum(max(len(r.measures), len(r.dimensions), len(r.dates)) for r in reports),
    )


def table(header, rows):
    def line(values):
        return (
            "| " + " | ".join(str(v).replace("|", "\\|").replace("\n", " ") for v in values) + " |"
        )

    yield line(header)
    yield line(["---"] * len(header))
    for row in rows:
        yield line(row)


def section(r):
    meta = r.metadata()
    title, english = pair(r.title)
    yield f"## {r.key}"
    yield f"\n**{title} · {english}**\n"
    yield pair(r.note)[0] + "\n"
    yield "可查看的岗位包括" + "、".join(x.label for x in roles(r)) + "。\n"

    def options(values, default):
        return "、".join(
            f"**{pair(label)[0]}**" if key == default else pair(label)[0]
            for key, label in values.items()
        )

    yield "按" + options(r.dates, next(iter(r.dates))) + "选取日期。\n"
    yield "可按" + options(meta["dimensions"], r.group) + "分组。\n"

    def rows():
        for m in r.measures:
            zh, en = pair(m.title)
            if m.key == meta["metric"]:
                zh = "**" + zh + "**"
            method = METHODS[m.mode]
            if m.mode == "ratio":
                method += " · 分母 `" + m.base + "`"
            yield zh, en, unit(m), method, "`" + m.key + "`", pair(m.note)[0] if m.note else ""

    yield from table(["指标", "Measure", "单位", "汇总", "字段", "口径提示"], rows())
    yield "\n[返回目录](#目录)\n"


def render(reports=REPORTS):
    validate(reports)
    count, number, rotations = sizes(reports)
    rows = [
        "<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->",
        "# 运营指标查询手册",
        "",
        "在[运营分析](metrics.md)选择报表，或在[业务问答](questions.md)输入「报表名 · 指标名」。例如「准点与停留 · 未交付结案票数」或 `Service & dwell · Jobs closed without delivery`。查询特定期间可另行指定日期口径。",
        "",
        "目录由实际报表生成。**粗体**标出默认日期、分组和指标。表中「—」表示数字没有额外单位。角色可用范围以相应公司的当前授权为准。",
        "",
        "## 目录",
        "",
        f"共 {count} 张报表、{number} 个指标。[查询测试](../ops/tests/test_catalog.py)按每张表中最长的选项列表轮换，共 {rotations} 次选取，并逐项核对 {2 * number} 个中英文全称。这里只列出检查规模。运行结果见对应版本的验收记录。",
        "",
    ]
    rows.extend(
        table(
            ["报表", "Report", "指标数", "日期选项", "分组选项"],
            (
                [
                    "[" + pair(r.title)[0] + "](#" + r.key + ")",
                    pair(r.title)[1],
                    len(r.measures),
                    len(r.dates),
                    len(r.dimensions),
                ]
                for r in reports
            ),
        )
    )
    rows += [
        "",
        "\u003e 百分比与均值按原始样本汇总。无可用分母时留空。请结合日期口径、样本数和核对明细判断结果。",
        "",
    ]
    for report in reports:
        rows.extend(section(report))
    return "\n".join(rows).strip() + "\n"


def check(write=False, target=TARGET):
    content = render()
    if write:
        target.write_text(content, encoding="utf-8")
    if not target.exists() or target.read_text(encoding="utf-8") != content:
        raise ValueError(
            "Report documentation changed. Run python scripts/check_suites.py --write-catalog"
        )
    count, number, rotations = sizes(REPORTS)
    print(
        f"Catalog: {count} reports, {number} measures, {rotations} selections, {2 * number} bilingual titles"
    )

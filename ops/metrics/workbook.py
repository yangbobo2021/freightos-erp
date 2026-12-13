# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Recompute the complete view before sending a typed, self-describing workbook."""

import json
from datetime import date
from decimal import Decimal
from tempfile import SpooledTemporaryFile

from rest_framework.exceptions import ValidationError

from ..access import Conflict
from ..models import Stage
from ..movement import Category, Direction, Mode
from ..reportbook import export
from .engine import evaluate

CHOICES = {
    "mode": dict(Mode.choices),
    "direction": dict(Direction.choices),
    "stage": dict(Stage.choices),
    "category": dict(Category.choices),
    "side": {"AR": "应收", "AP": "应付"},
    "pass_through": {"yes": "代收代付", "no": "常规费用"},
    "band": {
        "current": "未逾期",
        "late30": "1–30 天",
        "late60": "31–60 天",
        "late90": "61–90 天",
        "older": "超过 90 天",
    },
}


class Storage:
    """Spool only contributing rows so a full export does not retain each fact in RAM."""

    def __init__(self, file):
        self.file = file

    def append(self, row):
        self.file.write(json.dumps(row, ensure_ascii=False, default=str).encode() + b"\n")

    def __iter__(self):
        self.file.seek(0)
        for line in self.file:
            yield json.loads(line)


def val(num):
    return Decimal(num) if num is not None else None


def datum(x):
    return (val(x["value"]), x["n"], val(x.get("sum")), val(x.get("denominator")))


def labels(prefix):
    zh, en = prefix.split("|")
    return [
        (f"{zh}值|{en} value", 19),
        (f"{zh}样本|{en} observations", 19),
        (f"{zh}分子|{en} numerator", 19),
        (f"{zh}分母|{en} denominator", 20),
    ]


def pair(row):
    return (*datum(row["current"]), *datum(row["previous"]), row["count"], row["previous_count"])


PAIR = [
    *labels("本期|Current"),
    *labels("上期|Previous"),
    ("本期行数|Current rows", 17),
    ("上期行数|Prior rows", 17),
]


class AnalysisBook:
    def __init__(self, q, data, en):
        self.q = q
        self.data = data
        self.en = en
        self.spec = q.report
        self.dims = self.data["report"]["dimensions"]
        self.title = f"{data['office']} · {self.t(self.spec.title)} · {q.start} – {q.end}"
        self.unit = self.t(q.metric.unit)
        self.series = self.title + " · " + self.metric(q.metric)
        self.tables = []

    def t(self, v):
        first, sep, last = v.partition("|")
        return last if self.en and sep else first

    def metric(self, m):
        return self.t(m.title) + (" · " + self.t(m.unit) if m.unit else "")

    def label(self, k, label):
        if not label:
            return self.t("未登记|Unspecified")
        if k in (
            "state",
            "kind",
            "service",
            "relation",
            "reply",
            "channel",
            "reply_channel",
            "customer_reply",
            "selection",
            "strategy",
            "factor",
            "feedback",
            "assessment",
            "event",
            "leg",
        ):
            return self.t(label)
        if not self.en:
            return CHOICES.get(k, {}).get(label, label)
        return label

    def table(self, name, columns, rows, subtitle=None):
        self.tables.append(
            (self.t(name), subtitle or self.title, [(self.t(k), w) for k, w in columns], rows)
        )

    def criteria(self):
        q = self.q
        r = self.data
        pairs = [
            ("工作空间|Office", r["office"]),
            ("时区|Time zone", r["zone"]),
            ("查询业务日|Run date", q.today),
            ("报表|Report", self.t(self.spec.title)),
            ("统计口径|Definition", self.t(self.spec.note)),
            ("按日期|Date basis", self.t(self.spec.dates[q.by])),
            ("本期起|Current from", q.start),
            ("本期止|Current through", q.end),
            ("上期起|Previous from", date.fromisoformat(r["previous_from"])),
            ("上期止|Previous through", date.fromisoformat(r["previous_through"])),
            ("选中指标|Measure", self.metric(q.metric)),
            ("分组|Group by", self.t(self.dims[q.group])),
            ("粒度|Interval", q.grain),
            ("排序|Sort", q.sort),
            ("查询|Search", q.q),
            ("期末快照|Closing snapshot", q.report.snapshot),
            ("明细分组键|Drill group key", q.segment),
            ("明细分组|Drill group", self.label(q.group, r["selected_label"]) if q.segment else ""),
            ("明细时间段起|Drill interval start", q.slice),
            (
                "明细时间段止|Drill interval end",
                next((x["end"] for x in r["trend"] if x["start"] == q.slice), ""),
            ),
            ("明细贡献|Drill contribution", q.include),
            ("本期行数|Current records", r["current"]["count"]),
            ("上期行数|Prior records", r["previous"]["count"]),
            ("明细行数|Drill records", r["selected"]["count"]),
            ("计算版本|Definition version", r["version"]),
            ("核对摘要|Digest", r["digest"]),
        ]
        for k, value in pairs:
            yield self.t(k), value, ""
        for k, v in sorted(q.filters.items()):
            name = next((x["label"] for x in r["facets"][k]["choices"] if x["key"] == v), v)
            yield self.t(self.dims[k]), self.label(k, name), v
        if q.money:
            yield self.t("报表币种|Report currency"), q.money.target, ""
            sheet = q.money.basis()
            if sheet:
                yield self.t("估值日|Valuation date"), q.money.on, ""
                for k, name in [
                    ("number", "汇率表|Rate sheet"),
                    ("series", "系列|Series"),
                    ("edition", "公布版本|Edition"),
                    ("version", "记录版本|Record version"),
                    ("kind", "用途|Purpose"),
                    ("base", "基准币|Base currency"),
                    ("start", "适用起日|Valid from"),
                    ("end", "适用至|Valid through"),
                    ("jurisdiction", "适用市场|Market"),
                    ("source", "来源|Source"),
                    ("checksum", "来源摘要|Source digest"),
                ]:
                    yield self.t(name), sheet[k], ""
                yield self.t("汇率记录|Rate record"), f"/work/exchange-rates/{sheet['id']}", ""
            else:
                yield self.t("换算|Conversion"), self.t("无，仅原币|None, native only"), ""

    def measures(self):
        for m in self.spec.measures:
            yield (
                self.t(m.title),
                self.t(m.unit),
                m.mode,
                *datum(self.data["current"]["measures"][m.key]),
                *datum(self.data["previous"]["measures"][m.key]),
                *datum(self.data["selected"]["measures"][m.key]),
                self.t(m.note),
                m.key,
            )

    def rows(self):
        for row in self.data["results"]:
            yield (
                row["number"],
                date.fromisoformat(row["day"]),
                row["reference"],
                row["href"],
                *(val(row["values"].get(m.key)) for m in self.spec.measures),
                *(self.label(k, row["dimensions"][k]["label"]) for k in self.dims),
            )

    def details(self):
        for row in self.data["results"]:
            for name, value, href in row["details"]:
                yield row["number"], row["href"], self.t(name), value, href

    def write(self):
        r = self.data
        q = self.q
        self.table(
            "范围|Scope",
            [("条件|Field", 31), ("取值|Value", 98), ("筛选键|Filter key", 35)],
            self.criteria(),
        )
        self.table(
            "指标|Measures",
            [
                ("名称|Measure", 32),
                ("单位|Unit", 15),
                ("算法|Method", 15),
                *labels("本期|Current"),
                *labels("上期|Previous"),
                *labels("明细|Selected"),
                ("说明|Definition", 88),
                ("字段|Key", 26),
            ],
            self.measures(),
        )
        self.table(
            "分组|Groups",
            [(self.dims[q.group], 38), ("分组键|Key", 30), *PAIR],
            ((self.label(q.group, x["label"]), x["key"], *pair(x)) for x in r["groups"]),
            self.series,
        )
        self.table(
            "趋势|Trend",
            [
                ("起日|From", 18),
                ("至|Through", 18),
                ("上期起日|Previous from", 18),
                ("上期至|Previous to", 18),
                *PAIR,
            ],
            (
                (
                    *(
                        date.fromisoformat(x[k])
                        for k in ("start", "end", "previous_start", "previous_end")
                    ),
                    *pair(x),
                )
                for x in r["trend"]
            ),
            self.series,
        )
        self.table(
            "构成明细|Contributors",
            [
                ("编号|Number", 28),
                (self.spec.dates[q.by], 24),
                ("参考号|Reference", 35),
                ("来源路径|Source path", 38),
                *((self.metric(m), 28) for m in self.spec.measures),
                *((v, 26) for v in self.dims.values()),
            ],
            self.rows(),
        )
        self.table(
            "核对依据|Evidence",
            [
                ("编号|Number", 28),
                ("来源路径|Source path", 38),
                ("依据|Field", 31),
                ("内容|Evidence", 80),
                ("关联记录|Related path", 37),
            ],
            self.details(),
        )
        if q.money and (s := q.money.basis()):
            self.table(
                "估值依据|Valuation",
                [
                    ("币种|Unit", 18),
                    ("每单位基准币对应币值|Units per base", 31),
                    ("基准币|Base", 17),
                    ("目标币|Target", 19),
                    ("日期|Valuation date", 20),
                    ("版本|Edition", 25),
                ],
                (
                    (code, Decimal(rate), s["base"], q.money.target, q.money.on, s["edition"])
                    for code, rate in sorted(s["rates"].items())
                ),
            )
        return export(f"Analysis-{self.spec.key}-{q.end}", self.tables)


def download(workspace, q, params):
    digest = params.get("digest")
    if not digest or params.get("export") not in ("xlsx", "1"):
        raise ValidationError("请先打开分析核对结果，再导出当前视图。")
    with SpooledTemporaryFile(max_size=8 * 1024 * 1024, mode="w+b") as stream:
        data = evaluate(workspace, q, params, all_rows=True, records=Storage(stream))
        if data["digest"] != digest:
            raise Conflict("取数或筛选已变化，请刷新分析再导出。")
        return AnalysisBook(q, data, params.get("lang") == "en").write()

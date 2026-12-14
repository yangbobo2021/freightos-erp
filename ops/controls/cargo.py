# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Check records in a licensed, office-managed file. Do not infer classifications."""

import csv
import io
import re
from hashlib import sha256

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..boards.base import (
    command,
    group,
    label,
    link,
    note,
    option,
    page,
    register,
    state,
    suggestions,
    table,
)
from ..boards.forms import choice, csvfile, day, proof, text
from ..boards.freight import MODES, country, ensure
from ..localization import message as localized
from ..movement import Mode
from .models import CargoEdition
from .registers import CODES, INSPECT, Reviewable

FIELDS = ("key", "identifier", "classification", "name", "group", "source")
LIMITS = (60, 32, 80, 300, 80, 160)
HEADER = ",".join(FIELDS)
TRANSPORT = {m: MODES[m] for m in (Mode.AIR, Mode.OCEAN, Mode.ROAD, Mode.RAIL, Mode.RIVER)}
SLUG = "cargo-editions"


def scope(mode, jurisdiction=""):
    return mode.upper() + "-" + (jurisdiction or "ALL")


def digest(data):
    return sha256(data).hexdigest()


def parse(data):
    out = {}
    records = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    try:
        ensure(next(records, None) == list(FIELDS), "请按指定的六列顺序提交货物资料。")
        for row in records:
            if not row:
                continue
            number = records.line_num
            ensure(
                len(row) == len(FIELDS)
                and all(
                    (v.strip() or k == "group") and len(v) <= size and v.isprintable()
                    for k, v, size in zip(FIELDS, row, LIMITS, strict=True)
                ),
                localized("第 {0} 行有缺项、超长或格式不符的资料。", number),
            )
            item = dict(zip(FIELDS, (x.strip() for x in row), strict=True))
            key = item["key"].upper()
            ensure(
                re.fullmatch("[A-Z0-9][A-Z0-9_./-]{0,59}", key) and key not in out,
                localized("第 {0} 行的对照编号无效或重复。", number),
            )
            out[key] = dict(item, key=key)
            ensure(len(out) <= 20000, "每版资料最多两万条。")
    except csv.Error as exc:
        raise ValidationError("请核实货物资料的 CSV 文件结构。") from exc
    ensure(out, "货物资料缺少记录。")
    return out


def catalog(r):
    raw = bytes(r.payload)
    ensure(digest(raw) == r.checksum, "授权资料校验值不一致，请重新核实来源。")
    items = parse(raw)
    ensure(len(items) == r.rows, "货物资料行数与原版本不符。")
    return items


def deltas(current, prior):
    previous = set(prior)
    new = set(current)
    return {
        "added": sorted(new - previous),
        "removed": sorted(previous - new),
        "changed": sorted(key for key in new & previous if current[key] != prior[key]),
    }


COLUMNS = [
    "对照号|Key",
    "原编号|Identifier",
    "归类|Classification",
    "授权名称|Designation",
    "组别|Group",
    "资料位置|Source",
]
DIFF = {
    "added": "新增|Added",
    "removed": "移除|Removed",
    "changed": "变更|Changed",
}


def values(item):
    return [item[k] for k in FIELDS]


def lookup_table(current, prior, keys):
    return table(
        "条目对比|Entry comparison",
        ["版本|Edition", *COLUMNS],
        [
            [label(name), *values(items[key])]
            for key in keys
            for name, items in (("本版|Selected", current), ("基准|Baseline", prior))
            if key in items
        ],
    )


@register
class CargoEditions(Reviewable):
    slug = SLUG
    title = "特殊货物资料版本|Regulated cargo references"
    noun = "资料版本|Reference edition"
    subtitle = "仅导入有权使用的货物对照资料，按运输方式及适用地区复核|Check authorized records for a transport mode and jurisdiction"
    model = CargoEdition
    select = (*Reviewable.select, "baseline")
    columns = (
        "编号|File",
        "运输|Mode",
        "适用范围|Scope",
        "版本|Edition",
        "生效|From",
        "复核至|Through",
        "条目|Rows",
        "状态|State",
    )
    search = ("number", "code", "edition", "publisher", "checksum")

    def query(self):
        return super().query().defer("payload", "baseline__payload")

    def row(self, r):
        return [
            link(r, self.slug),
            label(TRANSPORT[r.mode]),
            r.code,
            r.edition,
            r.as_of,
            r.review_by,
            r.rows,
            state(r.state, CODES),
        ]

    def display(self, r):
        today = timezone.localdate()
        notes = []
        if not r.as_of <= today <= r.review_by:
            notes.append(
                note("当前日期不在可用期间。|Today falls outside the validity period.", "danger")
            )
        if r.state == "draft" and self.previous(r) != r.baseline:
            notes.append(
                note(
                    "在用版本已变化，请重新导入并复核。|The active edition changed. Re-import and review.",
                    "danger",
                )
            )
        if r.state == "draft" and r.baseline:
            notes.append(
                note(
                    "启用后将替代基准版本，关联的在办申报需要重新核实。|Approval replaces the baseline. Check open declarations again.",
                    "warning",
                )
            )
        current = catalog(r)
        old = catalog(r.baseline) if r.baseline_id else {}
        diff = deltas(current, old)
        keys = [key for kind in ("changed", "removed", "added") for key in diff[kind][:5]]
        return page(
            group(
                "准用范围|Authorized scope",
                [
                    ("范围|Scope", r.code),
                    ("版本|Edition", r.edition),
                    ("来源|Issuer", r.publisher),
                    ("生效日|From", r.as_of),
                    ("复核至|Through", r.review_by),
                    ("条目|Rows", r.rows),
                    ("基准|Baseline", link(r.baseline, self.slug) if r.baseline_id else ""),
                    ("SHA-256", r.checksum),
                ],
            ),
            self.audit(r),
            group(
                "与导入时基准版比较|Compared with baseline at intake",
                [(DIFF[k], len(v)) for k, v in diff.items()],
            ),
            lookup_table(current, old, keys) if keys else None,
            notes=[
                *notes,
                note(
                    "按变更、移除、新增各预览前五项。按对照号可逐项复核。|Shows up to five entries per change type. Search by key to check a specific row."
                ),
            ],
            extra={
                "changes": {k: len(v) for k, v in diff.items()},
                "checksum": r.checksum,
                "code": r.code,
            },
        )

    def validate_activation(self, r, prior):
        ensure(prior == r.baseline, "基准版本已有变化，请重新导入核对。")
        ensure(r.as_of <= timezone.localdate() <= r.review_by, "暂不在资料有效期内。")
        newer = CargoEdition.objects.filter(
            workspace=self.ws, code=r.code, state__in=["active", "superseded", "withdrawn"]
        )
        ensure(
            not newer.filter(as_of__gt=r.as_of).exists() and not newer.filter(pk__gt=r.pk).exists(),
            "请勿覆盖较新的数据。",
        )
        catalog(r)

    def activated(self, record, prior):
        if record.jurisdiction and not prior:
            from ..dossiers.declaration import on_scope

            on_scope(self.req, record)

    def updated(self, record):
        from ..dossiers.declaration import on_edition

        on_edition(self.req, record)

    @command(
        "new",
        "导入授权资料|Import authorized references",
        [
            choice("mode", "运输方式|Mode", TRANSPORT),
            country(
                "jurisdiction",
                "限国家或地区，留空为通用|Jurisdiction or blank for global",
                required=False,
            ),
            text("edition", "来源版本|Edition", 80),
            text("publisher", "发布方与资料依据|Publisher and source", 240),
            day("as_of", "生效日|Effective from"),
            day("review_by", "可用及复核截止|Valid and reviewed through"),
            csvfile("data", "UTF-8 货物对照表|UTF-8 cargo references", limit=4000000, hint=HEADER),
            proof("资料许可范围和版本依据|License scope and edition authority"),
        ],
        create=True,
        style="primary",
        help="每版导入完整表。对照号是机构内部逐项核实的编号，同一货项可在不同运输资料中使用不同编号。|Import a complete edition. Keys are office references. Each transport mode may use different keys.",
    )
    def new(self, r, d):
        code = scope(d["mode"], d["jurisdiction"])
        ensure(d["as_of"] <= d["review_by"], "请核对资料生效日和复核截止日期。")
        raw = d.pop("data").encode()
        index = parse(raw)
        same = CargoEdition.objects.filter(workspace=self.ws, code=code).defer("payload")
        ensure(not same.filter(edition__iexact=d["edition"]).exists(), "该范围已有同名资料版本。")
        return self.add(
            CargoEdition,
            "RS",
            code=code,
            author=self.req.member,
            baseline=same.filter(state="active").first(),
            checksum=digest(raw),
            payload=raw,
            rows=len(index),
            **d,
        )

    @command(
        "lookup",
        "核对条目|Check an entry",
        [text("key", "对照号|Reference key", 60)],
        roles=INSPECT,
        preview=True,
    )
    def lookup(self, r, d):
        key = d["key"].upper()
        current = catalog(r)
        prior = catalog(r.baseline) if r.baseline_id else {}
        ensure(key in current or key in prior, "本版和基准版本都没有该对照号。")
        return suggestions(
            "",
            [
                option(
                    "核实来源条目|Verify source entries",
                    key + " · " + r.edition,
                    {},
                    [lookup_table(current, prior, [key])],
                )
            ],
        )

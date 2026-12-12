# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Map once, explain every exception, and re-read the same file at confirmation."""

from collections import defaultdict
from dataclasses import replace
from itertools import zip_longest

from django.db.models import Q, prefetch_related_objects
from django.db.models.functions import Lower
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import Conflict, revise
from ..boards import sheets
from ..boards.base import (
    command,
    group,
    label,
    link,
    note,
    option,
    page,
    register,
    stamp,
    state,
    suggestions,
    table,
)
from ..boards.forms import choice, flag, lines, pair, proof, ref, sheetfile, text, validate
from ..boards.freight import PARTIES, canonical_digest, ensure
from ..models import Role
from . import cartage as op
from . import common as c
from . import intake, places, reading
from .models import RoadBatch, RoadOrder
from .orders import FORM

LIMIT = 200
PLACES = ("loading", "unloading")
INTERNAL = {"evidence", "equipment", "tare"}
FIELDS = {f.key: f for f in FORM if (not f.lookup or f.key in PLACES) and f.key not in INTERNAL}
LABELS = {k: f.label for k, f in FIELDS.items()} | {"skip": "忽略本列|Omit column"}
NAMES = {
    reading.fold(v): k
    for k, f in FIELDS.items()
    for v in (k, *pair(f.label), *reading.ALIASES.get(k, "").split("|"))
    if v
}
OPTIONS = {k: reading.choices(f.options) for k, f in FIELDS.items() if f.options}
OPTIONS["kind"].update(reading.choices(reading.KINDS))
OPTIONS["purpose"].update(reading.choices(reading.STEPS))
OPTIONS["exclusive"] = {"是": True, "否": False, "y": True, "n": False}
INPUT = [
    ref("customer", "委托方|Customer", PARTIES),
    text("reference", "批次参考号|Batch reference"),
    sheetfile(
        "data",
        "委托表格 · CSV / XLSX|Order file · CSV / XLSX",
        hint="单表最多 200 条。首行列名。可使用示例中的中英文列名。|Single sheet with up to 200 rows and a header. Chinese or English column names.",
    ),
    lines(
        "columns",
        "指定或更正映射|Column overrides",
        [text("column", "原始列名|Original heading"), choice("field", "委托字段|Map to", LABELS)],
        lo=0,
        hi=40,
        hint="不确定的列会在预览中提示。可返回为每个未知列指定字段或明确忽略。|Map or explicitly omit any unresolved columns after preview.",
    ),
]
REQUIRED = {k for k, f in FIELDS.items() if f.required and f.default is None} | {"category"}


def match(customer, header, overrides):
    names = list(map(reading.fold, header))
    ensure(len(set(names)) == len(names), "列名有重复，请拆分或重命名。")
    edits = {reading.fold(x["column"]): x["field"] for x in overrides}
    ensure(
        len(edits) == len(overrides) and set(edits) <= set(names), "更正列名有重复或与原文件不符。"
    )
    history = defaultdict(dict)
    for r in (
        RoadBatch.objects.filter(customer=customer, state="created")
        .only("columns", "number")
        .order_by("-pk")[:40]
    ):
        if [reading.fold(s["title"]) for s in r.columns] != names:
            continue
        for k, col in zip(names, r.columns, strict=True):
            if col["via"] == "manual" and col["field"] != "skip":
                history[k].setdefault(col["field"], r.number)
    mapped = []
    seen = set()
    errors = []
    for title, k in zip(header, names, strict=True):
        field = NAMES.get(k)
        via = "name"
        if k in edits:
            field, via = edits[k], "manual"
        elif not field and len(history[k]) == 1:
            field, via = next(iter(history[k].items()))
        if not field or field not in LABELS:
            field = ""
            via = ""
            errors.append("待指定列 · " + title)
        elif field in seen and field != "skip":
            errors.append("同一委托字段有多列 · " + title)
        seen.add(field)
        mapped.append(dict(title=title, field=field, via=via))
    if missing := sorted(REQUIRED - seen):
        errors.append("缺少必需列 · " + "、".join(pair(LABELS[k])[0] for k in missing))
    return mapped, errors


def column_table(mapped):
    sources = {"manual": "指定|Manual", "name": "列名|Heading", "": "未识别|Unknown"}
    return table(
        "字段映射|Column mapping",
        ["原始列|Column", "委托字段|Order field", "依据|Source"],
        [
            [
                col["title"],
                label(LABELS.get(col["field"], "待指定|Unresolved")),
                label(sources[col["via"]]) if col["via"] in sources else col["via"],
            ]
            for col in mapped
        ],
    )


def parse(board, customer, sites, fields, values):
    ensure(len(values) <= len(fields), "超出表头范围，请核对分隔符。")
    raw = {k: v for k, v in zip_longest(fields, values, fillvalue="") if k != "skip" and v != ""}
    ensure("category" in raw, "请指定货类。")
    addresses = {}
    origins = []
    for k in PLACES:
        p, method, _ = sites.resolve(k, raw.pop(k, ""), similar=False)
        ensure(p, pair(LABELS[k])[0] + "未唯一匹配，请使用可用场所代码。")
        addresses[k] = p
        origins.append((p.pk, p.version, method))
    for k, v in raw.items():
        if k in intake.CLOCKS:
            raw[k] = reading.clock(v, addresses[intake.CLOCKS[k]])
            ensure(raw[k], pair(LABELS[k])[0] + "时间不明确，请用完整日期、时间及 UTC 偏移。")
        elif k in reading.MULTIPLE:
            raw[k] = reading.amount(v, k)
            ensure(raw[k], pair(LABELS[k])[0] + "格式或单位不符。")
        elif k in OPTIONS:
            raw[k] = OPTIONS[k].get(reading.fold(v), v)
    if raw.get("kind") == "ftl":
        raw.setdefault("exclusive", True)
    vals = validate([f for k, f in FIELDS.items() if k not in PLACES], board.req, None, raw)
    vals.update(customer=customer, **addresses)
    op.validate(RoadOrder(workspace=board.ws, **vals))
    ensure(min(vals["collect_by"], vals["due"]) > timezone.now(), "提货或交货时段已过期。")
    return vals, origins


def plan(board, d):
    customer = d["customer"]
    digest, header, rows = sheets.read(d["data"], limit=LIMIT)
    previous = (
        RoadBatch.objects.filter(customer=customer, state="created")
        .filter(Q(reference__iexact=d["reference"]) | Q(digest=digest))
        .first()
    )
    if previous:
        raise Conflict("文件或批次参考号已受理 · " + previous.number)
    mapped, errors = match(customer, header, d["columns"])
    valid = {}
    if errors:
        return digest, mapped, valid, [(1, "", x) for x in errors], ""
    sites = reading.Sites(customer)
    fields = [x["field"] for x in mapped]
    subset = {}
    for k in PLACES:
        i = fields.index(k)
        for _, row in rows:
            if i < len(row):
                p = sites.resolve(k, row[i], similar=False)[0]
                if p:
                    subset[p.pk] = p
    prefetch_related_objects(list(subset.values()), "closures")
    seen = {}
    sources = {}
    for n, row in rows:
        idx = fields.index("reference")
        ref = row[idx] if idx < len(row) else ""
        try:
            data, origins = parse(board, customer, sites, fields, row)
            folded = reading.fold(ref)
            ensure(folded not in seen, f"委托号与第 {seen.get(folded)} 行重复。")
            seen[folded] = n
            valid[n] = data
            sources[n] = origins
        except ValidationError as exc:
            errors.append((n, ref[:120], sheets.message(exc.detail)))
    keys = [v["reference"].lower() for v in valid.values()]
    for reference, number in (
        RoadOrder.objects.filter(customer=customer)
        .exclude(state="void")
        .annotate(key=Lower("reference"))
        .filter(key__in=keys)
        .values_list("reference", "number")
    ):
        n = seen[reading.fold(reference)]
        errors.append((n, reference, "已有委托 " + number))
    snapshot = canonical_digest(
        customer.pk,
        customer.version,
        d["reference"],
        digest,
        mapped,
        sources,
        [(n, intake.references(vals)) for n, vals in valid.items()],
    )
    return digest, mapped, valid, sorted(errors), snapshot


def summary(rows):
    return table(
        "拟建委托|Proposed orders",
        [
            "行|Row",
            "委托号|Order reference",
            "场所|Locations",
            "提货窗口（当地）|Pickup (local)",
            "交付窗口（当地）|Delivery (local)",
            "货物|Goods",
            "件|Pcs",
            "kg",
            "m³",
        ],
        [
            [
                n,
                d["reference"],
                d["loading"].code + " → " + d["unloading"].code,
                places.at(d["loading"], d["ready"])
                + " – "
                + places.at(d["loading"], d["collect_by"]),
                places.at(d["unloading"], d["due_from"])
                + " – "
                + places.at(d["unloading"], d["due"]),
                d["goods"],
                d["packages"],
                str(d["weight"]),
                str(d["volume"]),
            ]
            for n, d in rows.items()
        ],
    )


@register
class Batches(c.RoadBoard):
    slug = intake.BATCHES
    model = RoadBatch
    title = "批量受理提送|Batch road intake"
    subtitle = "识别委托表列、核对场所及时间窗，整批确认。|Map columns, verify locations and confirm all rows together."
    noun = "委托批次|Intake batch"
    states = {"created": "已建单|Imported", "void": "已撤销|Cancelled"}
    read = (*c.INSPECT, Role.OPS)
    write = c.MOVES
    select = ("customer", "actor__user")
    search = ("number", "customer__name", "reference", "digest")
    filters = {"customer": "customer_id"}
    columns = [
        "批次|Batch",
        "委托方|Customer",
        "委托数|Orders",
        "经办|Operator",
        "受理时间|Imported",
        "状态|State",
    ]

    def row(self, r):
        return [
            link(r, self.slug, hint=r.reference),
            r.customer.name,
            r.count,
            r.actor.user.username,
            stamp(r.created_at),
            state(r.state, self.states),
        ]

    def display(self, r):
        return page(
            group(
                "受理依据|Intake record",
                [
                    ("批次参考号|Reference", r.reference),
                    ("委托方|Customer", r.customer.name),
                    ("SHA-256", r.digest),
                    ("经办|Operator", r.actor.user.username),
                    ("依据|Evidence", r.evidence),
                    ("撤销依据|Cancellation", r.reason),
                ],
            ),
            table(
                "批次明细|Order rows",
                ["行|Row", "委托|Order", "委托号|Reference", "场所|Locations", "状态|State"],
                [
                    [
                        x.source["row"],
                        link(x, op.ORDERS),
                        x.reference,
                        x.loading.code + " → " + x.unloading.code,
                        state(x.state, op.STATES),
                    ]
                    for x in r.orders.select_related("loading", "unloading").order_by("pk")
                ],
            ),
            column_table(r.columns),
            extra=dict(count=r.count, state=r.state),
        )

    @command(
        "scan",
        "识别表格|Map spreadsheet",
        INPUT,
        create=True,
        style="ai",
        preview=True,
        help="独立提送委托，请包含委托号、运输要求、阶段、提货点、交付点、提货开始、提货截止、交付开始、交付截止、品名、货类、件数、毛重、体积。|Standalone orders require reference, movement, phase, pickup, delivery, ready, collect_by, due_from, due, goods, category, packages, weight and volume.",
    )
    def scan(self, r, d):
        _, mapped, valid, errors, snapshot = plan(self, d)
        sections = [column_table(mapped)]
        if errors:
            sections.insert(
                0, table("待处理|Exceptions", ["行|Row", "委托号|Reference", "原因|Reason"], errors)
            )
            return suggestions(
                "",
                [
                    option(
                        "请修正后再预览|Correct and retry",
                        "尚未导入任何数据。|No records imported.",
                        {},
                        sections,
                    )
                ],
                "逐行检查未通过。|Validation failed.",
                [
                    note(
                        "整批暂缓。请调整映射或修改文件。|All rows are on hold. Adjust the mapping or source file.",
                        "warning",
                    )
                ],
            )
        sections.insert(0, summary(valid))
        return suggestions(
            "commit",
            [
                option(
                    [f"生成 {len(valid)} 份委托", f"Create {len(valid)} orders"],
                    [d["customer"].name] * 2,
                    {**d, "customer": d["customer"].pk, "snapshot": snapshot},
                    sections,
                )
            ],
            "核对每行及列映射。无偏移的时间按相应场所解释。|Check all rows and mappings. Unzoned times use the relevant site.",
        )

    @command(
        "commit",
        "核准批次|Approve batch",
        [
            *[replace(f, readonly=True) for f in INPUT],
            text("snapshot", "摘要|Digest", 64, readonly=True),
            flag("confirmed", "已核对各行与映射|I verified the rows and mapping"),
            proof("原件与核准依据|Source and evidence"),
        ],
        create=True,
        style="hidden",
    )
    def commit(self, r, d):
        ensure(d["confirmed"], "请核对表格及映射。")
        digest, mapped, valid, errors, snapshot = plan(self, d)
        if errors or not snapshot or snapshot != d["snapshot"]:
            raise Conflict("表格、场所或委托记录有变化，请重新预览。")
        batch = self.add(
            RoadBatch,
            "RB",
            customer=d["customer"],
            reference=d["reference"],
            digest=digest,
            columns=mapped,
            count=len(valid),
            actor=self.req.member,
            evidence=d["evidence"],
        )
        for n, row in valid.items():
            op.create(self, {**row, "evidence": d["evidence"], "batch": batch}, source={"row": n})
        return batch

    @command(
        "void",
        "整批撤销|Cancel batch",
        [proof("撤销依据|Cancellation evidence")],
        style="danger",
        when=lambda r: r.state == "created",
    )
    def void(self, r, d):
        ensure(
            not r.orders.exclude(state__in=["open", "void"]).exists(),
            "批次中已有派车计划或执行记录，请逐单核对。",
        )
        for order in r.orders.filter(state="open").order_by("-pk"):
            op.update(self, order, d, cancel=True)
        revise(r, state="void", reason=d["evidence"])

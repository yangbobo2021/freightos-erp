# SPDX-FileCopyrightText: 2026 yangbobo2021
import gzip
import hashlib

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import LEADS, record_event, revise
from ..boards.base import (
    Board,
    cell,
    command,
    group,
    label,
    link,
    note,
    page,
    register,
    route,
    state,
    table,
)
from ..boards.forms import Lookup, choice, code, csvfile, day, proof, text
from ..boards.freight import country, ensure
from ..controls.registers import CODES, INSPECT, REVIEW, TEAM, independent
from .models import Classification, TariffBook, TariffItem
from .parsing import COLUMNS, FLOWS, KINDS, stage

TARIFF_ITEMS = Lookup(
    TariffItem,
    ("code", "description", "hierarchy", "book__code", "book__jurisdiction"),
    lambda r: f"{r.book.jurisdiction} · {r.code} · {r.description[:90]} · {r.book.edition}",
    lambda q, req, obj: q.filter(usable=True, book__state="active").select_related("book"),
)


class CustomsBoard(Board):
    write = TEAM
    read = INSPECT
    module = "customs"


def check_code(x, jurisdiction, flow, at, until=None):
    b = x.book
    ensure(
        b.state == "active" and x.usable and b.jurisdiction == jurisdiction and b.flow == flow,
        "请选择同一国家和流向已生效的具体税号。",
    )
    ensure(b.valid_from <= at <= (until or at) <= b.valid_until, "使用日期超出本版税则的适用期间。")


def deactivate(req, book, state, reason):
    from .decisions import withdraw

    for c in (
        Classification.objects.filter(item__book=book, state="active")
        .select_related("item")
        .iterator(chunk_size=200)
    ):
        withdraw(req, c, "expired", reason)
    revise(book, state=state, reason=reason)
    record_event(req, book, "deactivate", status=state, reason=reason)


@register
class Books(CustomsBoard):
    model = TariffBook
    slug = "tariff-books"
    title = "税则版本|Tariff editions"
    noun = "版本|Edition"
    subtitle = "按法域和流向核对来源、有效期、品目层级及替换影响。|Review schedules, applicability and impact of replacement."
    states = CODES
    columns = [
        "编号|Number",
        "目录|Schedule",
        "法域|Jurisdiction",
        "流向|Flow",
        "版本|Edition",
        "有效至|Through",
        "条目|Items",
        "状态|State",
    ]
    filters = {"jurisdiction": "jurisdiction", "flow": "flow"}
    search = ("number", "code", "source", "edition", "jurisdiction", "checksum")
    select = ("author__user", "reviewer__user")

    def row(self, r):
        return [
            link(r, self.slug),
            r.code,
            r.jurisdiction,
            label(FLOWS[r.flow]),
            r.edition,
            str(r.valid_until),
            r.rows,
            state(r.state, self.states),
        ]

    def previous(self, r):
        return self.query().filter(code=r.code, state="active").exclude(pk=r.pk).first()

    def display(self, r):
        prior = self.previous(r)
        notices = [
            note(
                "可选表示允许送审。请核实来源使用权、条款、例外和生效时间。|Selectable items require review of data rights, measures, exceptions and effective dates."
            )
        ]
        if prior and r.state == "draft":
            affected = Classification.objects.filter(
                workspace=self.ws, item__book=prior, state="active"
            ).count()
            notices.append(
                note(
                    [
                        f"启用将替换 {prior.number}，有 {affected} 项在用归类须重审。",
                        f"Replacing {prior.number} will retire {affected} active classifications.",
                    ],
                    "warning",
                    route(self.slug, prior.pk),
                )
            )
        if not r.valid_from <= timezone.localdate() <= r.valid_until:
            notices.append(
                note("当前日期不在资料适用区间。|Today is outside the validity window.", "warning")
            )
        return page(
            group(
                "来源|Source",
                [
                    ("目录|Schedule", r.code),
                    ("法域|Jurisdiction", r.jurisdiction),
                    ("流向|Flow", label(FLOWS[r.flow])),
                    ("版本|Edition", r.edition),
                    ("资料类型|Format", label(KINDS[r.format])),
                    ("来源|Publisher", r.source),
                    ("文件校验|SHA-256", r.checksum),
                    ("有效期|Validity", f"{r.valid_from} → {r.valid_until}"),
                    ("查找品目|Browse", cell(r.number, route("tariff-items") + f"?book={r.pk}")),
                    ("经办|Submitted", r.author.user.username),
                    ("授权|Evidence", r.evidence),
                    ("复核人|Reviewed", r.reviewer.user.username if r.reviewer else ""),
                    ("核验依据|Decision", r.decision),
                    ("停用|Retirement", r.reason),
                ],
            ),
            table(
                "前十项|First ten entries",
                ["税号|Code", "说明|Label", "单位|Units", "适用|Use"],
                [
                    [link(x, "tariff-items", "code"), x.description, x.unit, permitted(x)]
                    for x in r.items.order_by("code")[:10]
                ],
            ),
            notes=notices,
            metrics=[
                ("条目|Entries", r.rows),
                ("可选|Selectable", r.usable),
                ("目录节点|Groupings", r.rows - r.usable),
            ],
        )

    @command(
        "new",
        "导入税则|Import schedule",
        [
            code("code", "目录代码|Schedule ID", 36),
            text("edition", "版本|Edition", 80),
            country("jurisdiction", "适用国家地区|Jurisdiction"),
            choice("flow", "适用流向|Flow", FLOWS),
            day("valid_from", "有效自|Effective date"),
            day("valid_until", "有效至|Through"),
            text("source", "原始出处|Authority", 300),
            csvfile("data", "UTF-8 品目表|UTF-8 CSV", hint=",".join(COLUMNS)),
            proof("授权、适用日期与资料核验|Authority, dates and evidence"),
        ],
        create=True,
        style="primary",
        help="可选品目 usable 填 1，目录层级填 0。官方归档与大表可用后台同步命令登记。|Use 1 for selectable entries and 0 for groupings. Use the sync command for large files and official archives.",
    )
    def new(self, r, d):
        data = d.pop("data").encode()
        return stage(self, {**d, "format": "csv"}, data)

    @command(
        "review",
        "复核税则|Review schedule",
        [
            choice("decision", "决定|Decision", REVIEW),
            proof("版本、出处及替换影响|Version, source and impact"),
        ],
        roles=LEADS,
        when=lambda r: r.state == "draft",
        style="primary",
    )
    def review(self, r, d):
        independent(self, r)
        ok = d["decision"] == "accept"
        if ok:
            prior = self.previous(r)
            ensure(r.valid_from <= timezone.localdate() <= r.valid_until, "仅在适用日期内启用。")
            try:
                checksum = hashlib.sha256(gzip.decompress(bytes(r.archive.payload))).hexdigest()
            except (OSError, EOFError) as exc:
                raise ValidationError("原件读取失败。") from exc
            ensure(
                checksum == r.checksum
                and r.items.count() == r.rows
                and r.items.filter(usable=True).count() == r.usable,
                "请核对税则完整性。",
            )
            if prior:
                ensure(prior.pk < r.pk and prior.valid_from <= r.valid_from, "请使用后续版本。")
                deactivate(self.req, prior, "superseded", r.number)
        revise(
            r,
            state="active" if ok else "rejected",
            reviewer=self.req.member,
            decision=d["evidence"],
        )

    @command(
        "retire",
        "撤回版本|Withdraw edition",
        [proof()],
        roles=LEADS,
        when=lambda r: r.state == "active",
    )
    def retire(self, r, d):
        deactivate(self.req, r, "withdrawn", d["evidence"])


def permitted(x):
    return label("可送审|Selectable" if x.usable else "仅目录|Grouping")


def item_info(r):
    return group(
        "适用税则|Tariff source",
        [
            ("资料版本|Edition", link(r.book, "tariff-books", "edition")),
            ("法域|Jurisdiction", r.book.jurisdiction),
            ("流向|Flow", label(FLOWS[r.book.flow])),
            ("编码|Code", r.code),
            ("说明|Description", r.description),
            ("层级|Parents", r.hierarchy),
            ("单位|Units", r.unit),
            ("用途|Use", permitted(r)),
            ("来源|Authority", r.book.source),
            ("备注|Notes", r.note),
        ],
    )


@register
class TariffItems(CustomsBoard):
    model = TariffItem
    slug = "tariff-items"
    title = "税则查询|Tariff search"
    noun = "税号|Code"
    subtitle = "按国家、编码和上级品目检索各版资料。|Find schedule items by code, jurisdiction or hierarchy."
    columns = [
        "税号|Code",
        "法域|Jurisdiction",
        "流向|Flow",
        "说明|Description",
        "用途|Use",
        "版本|Edition",
        "状态|Status",
    ]
    search = (
        "code",
        "book__jurisdiction",
        "book__code",
        "book__edition",
        "description",
        "hierarchy",
        "note",
    )
    filters = {"book": "book_id", "jurisdiction": "book__jurisdiction", "flow": "book__flow"}
    select = ("book",)
    order = ("-book_id", "code")

    def row(self, r):
        return [
            link(r, self.slug, "code"),
            r.book.jurisdiction,
            label(FLOWS[r.book.flow]),
            r.description,
            permitted(r),
            link(r.book, "tariff-books", "edition"),
            state(r.book.state, CODES),
        ]

    def display(self, r):
        others = (
            self.query()
            .filter(code__startswith=r.code[:6], book__state="active")
            .exclude(pk=r.pk)
            .order_by("book__jurisdiction", "book__flow", "code")[:60]
            if len(r.code) >= 6
            else []
        )
        extra = r.detail
        return page(
            item_info(r),
            group(
                "原始位置|Source locator",
                [
                    ("归档序号|Archive row", extra.get("row", "")),
                    ("脚注数|Footnotes", extra.get("notes", "")),
                    ("原记录号|Source ID", extra.get("source_id", "")),
                ],
            )
            if extra
            else None,
            table(
                "关联措施类型，须核对适用条件|Related measure types · verify applicability",
                ["代码|Code", "项目|Name"],
                sorted(extra.get("measures", {}).items()),
            )
            if extra.get("measures")
            else None,
            table(
                "前六位相同的在用条目 · 最多 60 项|Same first six digits · up to 60 active entries",
                ["法域|Jurisdiction", "方向|Flow", "编码|Number", "说明|Description", "版本|Book"],
                [
                    [
                        x.book.jurisdiction,
                        label(FLOWS[x.book.flow]),
                        link(x, self.slug, "code"),
                        x.description,
                        link(x.book, "tariff-books", "edition"),
                    ]
                    for x in others
                ],
            ),
            notes=[
                note(
                    "相同前缀用于比对。其他法域及流向须重新核实。|Shared prefixes are for comparison. Verify jurisdiction and movement separately."
                )
            ],
        )

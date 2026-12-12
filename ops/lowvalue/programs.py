# SPDX-FileCopyrightText: 2026 yangbobo2021
import re

from ..access import LEADS, record_event, revise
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
from ..boards.forms import area, choice, code, count, day, flag, proof, text
from ..boards.freight import MODES, country, currency, ensure, money
from ..borders.library import EU
from ..controls.registers import CODES, REVIEW, independent
from ..money import formatted, require_amount
from ..tariff.books import CustomsBoard
from .models import ParcelProgram

PROG = "parcel-programs"
BATCH = "parcel-clearance"
LINES = "clearance-parcels"
SOURCE = {
    "AU": "https://www.abf.gov.au/importing-exporting-and-manufacturing/importing/how-to-import/import-declaration",
    "EU": "https://taxation-customs.ec.europa.eu/news/guidance-and-legal-text-temporary-flat-fee-low-value-imports-which-will-apply-until-1-july-2028-2026-06-08_en",
    "NZ": "https://www.customs.govt.nz/business/goods-levies/goods-levies-2026-changes",
    "US": "https://www.cbp.gov/sites/default/files/2025-08/factsheet_suspension_of_duty-free_de_minimis_treatment.pdf",
    "GB": "https://www.gov.uk/guidance/technical-handbook-on-bulk-import-reduced-data-set-birds/eligibility-criteria-for-birds",
    "CA": "https://cbsa-asfc.gc.ca/publications/dm-md/d17/d17-4-0-eng.html",
}
NAMES = {
    "GB": "HMRC · BIRDS",
    "AU": "ABF · SAC",
    "NZ": "NZ Customs · LVG",
    "CA": "CBSA · CLVS",
    "EU": "EU · Low value imports",
    "US": "CBP · Review required",
    "local": "核定的本地渠道|Reviewed local program",
}
GROUPS = {
    "order": "按卖家及订单|Seller and order",
    "buyer": "按收件人|Recipient",
    "parcel": "逐包|Parcel",
    "full": "全部常规申报|Full entry only",
}
WARNING = "按当期当地依据并经主管复核。不得以低值标签推定税费、资格或放行。|Confirm current local conditions. A low value does not establish tax treatment, eligibility or release."
REGION = [
    country("jurisdiction", "进口法域|Import jurisdiction"),
    choice("mode", "方式|Mode", MODES),
]
FORM = [
    *REGION,
    code("code", "方案代码|Code"),
    text("edition", "版本|Edition", 60),
    choice("scheme", "当地参考|Program", NAMES),
    text("source", "时效及适用依据|Current source", 500),
    text("channel", "报送渠道|Channel", 160),
    text("authorization", "企业授权及程序核验|Operator authorization", 160),
    currency(),
    choice("aggregate", "合并口径（同一适用日）|Aggregation per effective day", GROUPS),
    money("limit", "合并上限（全常规填 0）|Grouping limit (0 for full entry)", lo="0"),
    flag("inclusive", "含上限|Inclusive", True),
    count("hs_digits", "所需商品编码位数|Commodity code digits required", lo=0, hi=16, default=6),
    area(
        "excluded",
        "不适用的商品编码前缀（逗号分隔）|Ineligible commodity code prefixes (comma-separated)",
        3000,
    ),
    flag("tax_proof", "要求税务凭证|Require tax reference", True),
    day("valid_from", "有效自|From"),
    day("valid_until", "有效至|Through"),
    proof("适用条件复核资料|Eligibility evidence"),
]


def region(market):
    return "EU" if market in EU else market


@register
class Programs(CustomsBoard):
    slug = PROG
    model = ParcelProgram
    title = "低值包裹申报方案|Parcel clearance programs"
    noun = "包裹方案|Parcel program"
    subtitle = "由关务核准低值程序、合并上限、逐包资料和必须转常规的条件。|Review eligibility, aggregation and exclusions for cross-border parcel clearance."
    search = ("number", "code", "scheme", "jurisdiction", "channel", "authorization", "edition")
    filters = {"jurisdiction": "jurisdiction", "mode": "mode"}
    columns = [
        "代码|Code",
        "版本|Edition",
        "进口法域|Jurisdiction",
        "方式|Mode",
        "渠道|Channel",
        "口径|Basis",
        "上限|Limit",
        "状态|State",
    ]
    select = ("author__user", "reviewer__user")
    states = CODES

    def row(self, r):
        return [
            link(r, self.slug, "code"),
            r.edition,
            r.jurisdiction,
            label(MODES[r.mode]),
            r.channel,
            label(GROUPS[r.aggregate]),
            formatted(r.limit, r.currency) + " " + r.currency,
            state(r.state, CODES),
        ]

    def overview(self, q):
        return page(notes=[note(WARNING)])

    def display(self, r):
        return page(
            group(
                "适用资料|Terms",
                list(zip(self.columns, self.row(r), strict=True))
                + [
                    ("参考|Program", label(NAMES[r.scheme])),
                    ("依据|Source", r.source),
                    ("企业授权|Authorization", r.authorization),
                    ("含上限|Inclusive", label("是|Yes" if r.inclusive else "否|No")),
                    ("编码位数|Digits", r.hs_digits),
                    ("排除前缀|Exclusions", ", ".join(r.excluded)),
                    (
                        "税务凭证|Tax evidence",
                        label("必填|Required" if r.tax_proof else "按需|Where applicable"),
                    ),
                    ("适用|Period", f"{r.valid_from} – {r.valid_until}"),
                    ("准备|Owner", r.author.user.username),
                    ("条件|Evidence", r.evidence),
                    ("复核人|Reviewer", r.reviewer.user.username if r.reviewer_id else ""),
                    ("结论|Assessment", r.decision),
                    ("停用|Reason", r.reason),
                ],
            ),
            table(
                "最近受理|Recent batches",
                ["批次|Batch", "包裹|Parcels"],
                [[link(x, BATCH), x.parcel_count] for x in r.batches.order_by("-pk")[:25]],
            ),
            extra={"state": r.state},
        )

    @command(
        "plan",
        "核对当地依据|Find local guidance",
        REGION,
        create=True,
        preview=True,
        style="primary",
    )
    def plan(self, r, d):
        k = region(d["jurisdiction"])
        opts = []
        if k in SOURCE:
            initial = dict(d, scheme=k, source=SOURCE[k], channel=NAMES[k])
            if k == "US":
                initial.update(aggregate="full", limit="0")
            opts.append(
                option(
                    NAMES[k],
                    WARNING,
                    initial,
                    [group("参考资料|Reference", [("来源|Source", SOURCE[k])])],
                )
            )
        opts.append(option(NAMES["local"], WARNING, dict(d, scheme="local")))
        return suggestions("new", opts, WARNING)

    @command("new", "建立包裹方案|New program", FORM, create=True, help=WARNING)
    def new(self, r, d):
        ensure(d["scheme"] in ("local", region(d["jurisdiction"])), "方案与进口法域不符。")
        ensure(
            d["scheme"] != "US" or d["aggregate"] == "full",
            "所选美方参考仅支持转常规，须另行确认当前资格。",
        )
        ensure(d["valid_from"] <= d["valid_until"], "请核对方案有效期。")
        if d["aggregate"] == "full":
            ensure(d["limit"] == 0, "全常规方案上限请填 0。")
        else:
            require_amount(d["limit"], d["currency"])
        d["excluded"] = sorted(
            set(digit for x in re.split(r"[,，\s]+", d["excluded"]) if (digit := x.strip()))
        )
        ensure(
            all(re.fullmatch("[0-9]{1,16}", k) for k in d["excluded"]),
            "商品编码前缀须为一到十六位数字。",
        )
        existing = self.query().filter(code=d["code"])
        ensure(not existing.filter(edition=d["edition"]).exists(), "方案版本已存在。")
        ensure(
            not existing.exclude(jurisdiction=d["jurisdiction"], mode=d["mode"]).exists(),
            "更新方案时请保持地区和方式。",
        )
        return self.add(ParcelProgram, "LVP", author=self.req.member, **d)

    @command(
        "review",
        "复核方案|Review program",
        [choice("decision", "决定|Decision", REVIEW), proof()],
        roles=LEADS,
        when=lambda r: r.state == "draft",
    )
    def review(self, r, d):
        independent(self, r)
        ok = d["decision"] == "accept"
        if ok and (old := self.query().filter(code=r.code, state="active").first()):
            ensure(old.pk < r.pk, "请使用最新版本。")
            revise(old, state="superseded", reason=r.number)
            record_event(self.req, old, "superseded", replacement=r.number)
        revise(
            r,
            state="active" if ok else "rejected",
            reviewer=self.req.member,
            decision=d["evidence"],
        )

    @command(
        "withdraw", "停用|Withdraw", [proof()], roles=LEADS, when=lambda r: r.state == "active"
    )
    def withdraw(self, r, d):
        revise(r, state="withdrawn", reason=d["evidence"])

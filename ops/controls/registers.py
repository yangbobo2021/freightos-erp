# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..access import LEADS, record_event, revise
from ..boards.base import (
    Board,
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
from ..boards.forms import Lookup, choice, code, count, csvfile, day, flag, lines, proof, ref, text
from ..boards.freight import CATEGORIES, DIRECTIONS, MODES, country, ensure
from ..models import Role
from . import sources
from .models import ScreeningList, TradeControl

TEAM = (*LEADS, Role.CUSTOMS)
INSPECT = (*TEAM, Role.AUDITOR)
REVIEW = {"accept": "批准|Approve", "decline": "退回|Reject"}
CODES = {
    "draft": "待审|Pending",
    "active": "在用|Active",
    "rejected": "退回|Rejected",
    "superseded": "历史|Replaced",
    "withdrawn": "撤销|Withdrawn",
}
MEASURES = {
    "screen": "当事方筛查|Screen parties",
    "permit": "核验许可|Permit check",
    "stop": "暂停办理|Block",
}
ACTIVE = Lookup(
    ScreeningList,
    ("number", "code", "edition", "publisher"),
    lambda x: f"{x.code} · {x.edition} · {x.review_by}",
    {"state": "active"},
)


def independent(board, r):
    ensure(r.author_id != board.req.member.pk, "请由另一位有权人员复核。")


class Reviewable(Board):
    module = "controls"
    write = TEAM
    read = INSPECT
    states = CODES
    select = ("author__user", "reviewer__user")

    def audit(self, r):
        return group(
            "核验依据|Review trail",
            [
                ("经办|Author", r.author.user.username),
                ("原始依据|Authority", r.evidence),
                ("复核人|Reviewer", r.reviewer.user.username if r.reviewer_id else ""),
                ("核准依据|Decision", r.decision),
                ("停用依据|Withdrawal", r.reason),
            ],
        )

    def updated(self, record):
        from .service import reopen_affected

        reopen_affected(self.req, record)

    def activated(self, record, prior):
        pass

    def previous(self, r):
        return self.query().filter(code=r.code, state="active").exclude(pk=r.pk).first()

    @command(
        "review",
        "复核启用|Review and activate",
        [
            choice("decision", "决定|Decision", REVIEW),
            proof("来源、范围与差异核对|Authority, scope and variance review"),
        ],
        when=lambda r: r.state == "draft",
        roles=LEADS,
        style="primary",
    )
    def review(self, r, d):
        independent(self, r)
        accept = d["decision"] == "accept"
        if accept:
            prior = self.previous(r)
            self.validate_activation(r, prior)
            if prior:
                revise(prior, state="superseded", reason=r.number)
                record_event(self.req, prior, "superseded", replacement=r.number)
                self.updated(prior)
        revise(
            r,
            state="active" if accept else "rejected",
            decision=d["evidence"],
            reviewer=self.req.member,
        )
        if accept:
            self.activated(r, prior)

    @command(
        "withdraw", "停止使用|Withdraw", [proof()], roles=LEADS, when=lambda r: r.state == "active"
    )
    def withdraw(self, r, d):
        revise(r, state="withdrawn", reason=d["evidence"])
        self.updated(r)


def source_details(x):
    return group(
        "来源定位|Source details",
        [
            ("来源机构|Agency", x["agency"]),
            ("编号|Source ID", x["key"]),
            ("主体|Entity", x["name"]),
            ("命中名称|Matched", x["matched"]),
            ("地址|Addresses", x["address"]),
            ("计划|Programs", x["program"]),
            ("来源资料|Reference", x["reference"]),
        ],
    )


@register
class Lists(Reviewable):
    slug = "screening-lists"
    title = "受限方名单|Screening lists"
    noun = "名单版本|List edition"
    subtitle = "独立复核来源与版本，按原名和别名查找待核对象。|Review list provenance and check names and aliases."
    model = ScreeningList
    columns = [
        "编号|Number",
        "名单|Code",
        "版本|Edition",
        "数据日期|As of",
        "复核截止|Review by",
        "记录|Records",
        "状态|State",
    ]
    search = ("number", "code", "edition", "publisher", "checksum")

    def row(self, r):
        return [
            link(r, self.slug),
            r.code,
            r.edition,
            str(r.as_of),
            str(r.review_by),
            r.rows,
            state(r.state, CODES),
        ]

    def display(self, r):
        prior = self.previous(r)
        notices = [
            note(
                "命中须结合各机构原始发布、主体身份和适用条款复核。无命中也须核验其他适用限制。|Check each possible hit against the issuing authority, identity and applicable terms. Other controls may still apply."
            )
        ]
        if r.review_by < timezone.localdate():
            notices.append(
                note(
                    "本版已过内部复核日，无法用于新结论。|Past internal review date. Not valid for new decisions.",
                    "warning",
                )
            )
        if r.unsearchable:
            notices.append(
                note(
                    [
                        f"有 {r.unsearchable} 个别名没有可索引字符，请检查原件。",
                        f"{r.unsearchable} aliases have no searchable characters. Check the original.",
                    ],
                    "warning",
                )
            )
        if prior and prior.rows > r.rows:
            notices.append(
                note(
                    "记录数少于在用版本，请核对下载完整性与机构增减。|Fewer entries than the current edition. Verify completeness and included agencies.",
                    "warning",
                )
            )
        counts = prior.sources if prior else {}
        return page(
            group(
                "来源版本|Edition",
                [
                    ("来源代码|Code", r.code),
                    ("发布方|Publisher", r.publisher),
                    ("版本|Edition", r.edition),
                    (
                        "导入方式|Method",
                        label("公开文件直取|Official download")
                        if r.fetched
                        else label("文件导入|File import"),
                    ),
                    ("文件校验|SHA-256", r.checksum),
                    ("数据日期|As of", str(r.as_of)),
                    ("复核截止|Review by", str(r.review_by)),
                    ("对比版本|Compare", link(prior, self.slug) if prior else ""),
                ],
            ),
            table(
                "分来源核验|Source reconciliation",
                ["来源机构|Agency", "本版|This edition", "对比版本|Comparison"],
                [
                    [k, r.sources.get(k, 0), counts.get(k, 0) if prior else ""]
                    for k in sorted(set(counts) | set(r.sources))
                ],
            ),
            self.audit(r),
            notes=notices,
            metrics=[
                ("记录|Entries", r.rows),
                ("别名|Aliases", r.aliases),
                ("不可检索别名|Unsearchable", r.unsearchable),
            ],
        )

    def validate_activation(self, r, prior):
        ensure(r.review_by >= timezone.localdate(), "已过复核日期，请提供更新资料。")
        ensure(not prior or (prior.as_of <= r.as_of and prior.pk < r.pk), "请勿覆盖较新的数据。")
        entries, _, _ = sources.index(r.workspace_id, r.pk, r.checksum, r.format)
        ensure(len(entries) == r.rows, "名单原件与记录总数不一致。")

    @command(
        "new",
        "导入授权名单|Import approved source",
        [
            code("code", "名单代码|Source code", 32),
            text("edition", "数据版本|Edition", 80),
            text("publisher", "发布机构或原始出处|Publisher or authority", 240),
            day("as_of", "数据日期|As of"),
            day("review_by", "内部复核截止|Review by"),
            csvfile(
                "data",
                "UTF-8 名单|UTF-8 list",
                hint="agency,id,name,aliases,addresses,programs,reference",
            ),
            proof("使用授权与完整性依据|Authority and file verification"),
        ],
        create=True,
        style="primary",
        help="别名用英文分号分隔。大文件和官方 CSL 使用后台同步命令。|Separate aliases with semicolons. Use the sync command for large files or ITA CSL.",
    )
    def new(self, r, d):
        raw = d.pop("data").encode()
        return sources.stage(self, raw, d)

    @command(
        "check",
        "检索主体|Look up name",
        [
            text("name", "主体名称|Name", 240),
            count("threshold", "最低相似度|Similarity threshold", 60, 100, default=86),
        ],
        roles=INSPECT,
        preview=True,
        style="ai",
    )
    def check(self, r, d):
        rows = sources.lookup(r, d["name"], d["threshold"])
        return suggestions(
            "",
            [
                option(
                    x["candidate"]["name"],
                    sources.KINDS[x["method"]],
                    {},
                    [source_details(x["candidate"])],
                    str(x["score"]) + "/100",
                )
                for x in rows[:25]
            ],
            [
                f"本版查到 {len(rows)} 个候选，最多显示 25 项。检索不形成审核结论。",
                f"{len(rows)} candidates in this edition. Up to 25 shown. Lookups do not create a decision.",
            ],
        )


@register
class Rules(Reviewable):
    model = TradeControl
    slug = "trade-controls"
    title = "贸易核查条件|Trade controls"
    noun = "核查条件|Control"
    subtitle = "按线路、国家和货物设定启运及放行前的复核要求。|Define shipment checks by lane, jurisdiction and goods."
    search = ("number", "code", "name", "origin", "destination", "jurisdiction", "hs")
    columns = [
        "编号|Number",
        "条件|Rule",
        "司法辖区|Jurisdiction",
        "线路|Lane",
        "措施|Action",
        "复核截止|Review by",
        "状态|Status",
    ]

    def row(self, r):
        return [
            link(r, self.slug),
            r.name,
            r.jurisdiction,
            (r.origin or "*") + " → " + (r.destination or "*"),
            label(MEASURES[r.measure]),
            str(r.through),
            state(r.state, CODES),
        ]

    def validate_activation(self, r, prior):
        from .service import editions

        ensure(not prior or r.pk > prior.pk, "请勿替换较新的规则。")
        ensure(r.through >= timezone.localdate(), "条件已到期。")
        editions(self.ws, r.sources)

    def display(self, r):
        prior = self.previous(r)
        return page(
            group(
                "适用条件|Applicability",
                [
                    ("代码|Code", r.code),
                    ("说明|Name", r.name),
                    ("适用辖区|Jurisdiction", r.jurisdiction),
                    ("始发国|Origin", r.origin or "*"),
                    ("目的国|Destination", r.destination or "*"),
                    ("运输|Mode", label(MODES[r.mode]) if r.mode else "*"),
                    ("方向|Direction", label(DIRECTIONS[r.direction]) if r.direction else "*"),
                    ("货类|Category", label(CATEGORIES[r.category]) if r.category else "*"),
                    ("商品编码前缀|HS prefix", r.hs or "*"),
                    ("要求|Measure", label(MEASURES[r.measure])),
                    (
                        "必须完整发收货人|Require both parties",
                        label("是|Yes" if r.require_parties else "否|No"),
                    ),
                    (
                        "空运资质|Air credential",
                        label("必须|Required" if r.air_proof else "另核|Separate check"),
                    ),
                    ("名单|Lists", ", ".join(r.sources)),
                    ("名称匹配阈值|Threshold", r.threshold),
                    ("最长有效天数|Validity days", r.days),
                    ("规则复核截止|Review by", str(r.through)),
                    ("对比版本|Current active version", link(prior, self.slug) if prior else ""),
                ],
            ),
            self.audit(r),
            notes=[
                note(
                    "同代码新版本批准后替换旧版本。规则过期会暂停受影响的交接。|Approval supersedes the active version with this code. Overdue rules pause affected handovers."
                )
            ],
        )

    @command(
        "new",
        "起草核查条件|Draft control",
        [
            code("code", "规则代码|Code", 32),
            text("name", "说明|Name"),
            country("jurisdiction", "适用辖区|Jurisdiction"),
            country("origin", "始发国|Origin", required=False),
            country("destination", "目的国|Destination", required=False),
            choice("mode", "运输|Mode", MODES, required=False),
            choice("direction", "业务方向|Direction", DIRECTIONS, required=False),
            choice("category", "货类|Category", CATEGORIES, required=False),
            text("hs", "商品编码前缀|HS prefix", 12, False),
            flag("require_parties", "必须填写发货人和收货人|Require shipper and consignee", True),
            flag("air_proof", "必须核实托运人资质|Require shipper credential"),
            choice("measure", "要求|Measure", MEASURES),
            lines(
                "sources",
                "使用名单|Screening sources",
                [ref("release", "选用当前来源|Current source", ACTIVE)],
                lo=0,
                hi=20,
            ),
            count("threshold", "最低名称相似度|Minimum similarity", 60, 100, default=86),
            count("days", "单次核查有效天数|Review valid days", 1, 365, default=7),
            day("through", "条件复核截止|Control review by"),
            proof("政策及授权依据|Policy and authority"),
        ],
        create=True,
        style="primary",
        help="空白限制字段适用于全部。商品编码条件需逐项核对，未填编码的货项须先补全。|Blank filters allow all. HS-specific controls require item-level codes.",
    )
    def new(self, r, d):
        d["sources"] = sorted(set(x["release"].code for x in d["sources"]))
        ensure(
            d["measure"] != "screen" or d["sources"] or d["air_proof"], "请设置至少一种核查要求。"
        )
        ensure(not d["air_proof"] or d["mode"] == "air", "空运托运人资质需限定运输方式为空运。")
        ensure(
            not d["hs"] or (d["hs"].isascii() and d["hs"].isdigit() and len(d["hs"]) >= 2),
            "请提供 2 至 12 位数字前缀。",
        )
        ensure(d["through"] >= timezone.localdate(), "复核截止日已过。")
        return self.add(TradeControl, "TC", author=self.req.member, **d)

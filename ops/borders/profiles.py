# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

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
from ..boards.forms import choice, code, count, day, flag, lines, proof, text
from ..boards.freight import MODES, country, ensure
from ..controls.registers import CODES, REVIEW, independent
from ..tariff.books import CustomsBoard
from ..tariff.parsing import FLOWS
from . import policy as rules
from .library import template
from .models import BorderProfile

ROUTE = [
    country("jurisdiction", "法域|Jurisdiction"),
    choice("flow", "流向|Flow", FLOWS),
    choice("mode", "限运输方式|Mode restriction", MODES, required=False),
]
FIELD_SET = [
    code("key", "字段代码|Field key", 32),
    text("zh", "中文或当地名称|Chinese or local name", 70),
    text("en", "英文名称|English name", 90),
    choice("scope", "层级|Level", rules.LEVELS, default="header"),
    choice("kind", "类型|Type", rules.TYPES, default="code"),
    count("length", "文本或代码长度|Text or code limit", hi=300, default=60),
    choice("condition", "要求|Requirement", rules.CONDITIONS, default="always"),
    choice("source", "预填来源|Prefill from", rules.SOURCES, required=False),
    code("allowed", "受控值，逗号分隔|Allowed codes, comma separated", 500, False),
]
NEW = [
    *ROUTE,
    code("code", "规则编号|Rule code", 32),
    text("edition", "版本|Edition", 60),
    text("authority", "申报系统或机构|System or authority", 180),
    choice("channel", "递交渠道|Channel", rules.CHANNELS, default="broker"),
    text("recipient", "授权代理或办理单位|Authorized recipient", 180),
    day("valid_from", "开始适用|Valid from"),
    day("valid_until", "适用至|Through"),
    count("code_digits", "商品编码位数，0 不限|Code length, 0 to skip", lo=0, hi=16, default=0),
    flag(
        "mandatory",
        "对该起运或目的地强制申报，直至停用|Require filing on matching routes until withdrawn",
    ),
    text("source", "当地依据或文档链接|Local materials or references", 600),
    lines("fields", "本地字段|Local fields", FIELD_SET, lo=0, hi=70),
    lines(
        "documents",
        "另需随附单证|Additional documents",
        [choice("kind", "单证类型|Document type", rules.DOCS)],
        lo=0,
        hi=7,
    ),
    proof("核实适用范围、当地要求和委托权限的依据|Local applicability, requirements and mandate"),
]
CAUTION = "参考项须按实际申报类别、当地规范、准入和版本调整后复核。选择接口不会连接或发送。|Check procedure, local release, authorization and schema version. Choosing a gateway does not connect or transmit."


def scope(f):
    return table(
        "区域字段|Regional fields",
        [
            "代码|Key",
            "名称|Field",
            "层级|Level",
            "要求|Required",
            "格式|Format",
            "预填来源|Source",
            "受控值|Allowed",
        ],
        [
            [
                x["key"],
                label([x["zh"], x["en"]]),
                label(rules.LEVELS[x["scope"]]),
                label(rules.CONDITIONS[x["condition"]]),
                label(rules.TYPES[x["kind"]]),
                label(rules.SOURCES[x["source"]]) if x["source"] else "",
                x["allowed"],
            ]
            for x in f
        ],
    )


def proposal(d):
    fields = template(d["jurisdiction"], d["flow"])
    choices = []
    if fields:
        choices.append(
            option(
                fields["authority"],
                "按公开渠道起草，请核对每一个字段。|Initial terms for local review.",
                {**d, **fields},
                [
                    scope(fields["fields"]),
                    group("资料|Sources", [("公开参考|Public references", fields["source"])]),
                ],
            )
        )
    choices.append(
        option(
            "本地定义|Define local requirements",
            "按代理要求、企业指令或当地资料逐项录入。|Use your broker instructions or other local evidence.",
            d,
        )
    )
    return suggestions("new", choices, CAUTION)


@register
class Profiles(CustomsBoard):
    slug = rules.PROFILES
    model = BorderProfile
    title = "地区申报规则|Regional filing rules"
    noun = "规则版本|Rule edition"
    subtitle = "由关务核准不同地区、运输方式的本地字段、单证要求和交接渠道。|Review local fields, documents and filing channels by market and mode."
    select = ("author__user", "reviewer__user")
    states = CODES
    search = ("number", "code", "edition", "jurisdiction", "recipient", "authority")
    filters = {"jurisdiction": "jurisdiction", "flow": "flow", "mode": "mode"}
    columns = [
        "规则|Rule",
        "法域|Market",
        "方向|Flow",
        "方式|Mode",
        "系统|System",
        "渠道|Channel",
        "版本|Edition",
        "适用至|Through",
        "状态|State",
    ]

    def row(self, p):
        return [
            link(p, self.slug, "code"),
            p.jurisdiction,
            label(FLOWS[p.flow]),
            label(MODES[p.mode]) if p.mode else label("全部|All"),
            p.authority,
            label(rules.CHANNELS[p.channel]),
            p.edition,
            str(p.valid_until),
            state(p.state, self.states),
        ]

    def overview(self, q):
        return page(
            notes=[note(CAUTION)],
            metrics=[
                ("在用|Active", q.filter(state="active").count()),
                ("强制申报|Mandatory", q.filter(mandatory=True, state="active").count()),
                (
                    "已过期仍启用|Expired in use",
                    q.filter(state="active", valid_until__lt=timezone.localdate()).count(),
                ),
            ],
        )

    def display(self, p):
        return page(
            group(
                "申报规则|Filing rule",
                [
                    ("规则|Rule", p.code + " · " + p.edition),
                    ("法域|Jurisdiction", p.jurisdiction),
                    ("方向|Flow", label(FLOWS[p.flow])),
                    ("运输方式|Mode", label(MODES[p.mode]) if p.mode else label("不限|All")),
                    ("接收|Recipient", p.recipient),
                    ("申报系统|Authority", p.authority),
                    ("渠道|Channel", label(rules.CHANNELS[p.channel])),
                    ("适用期间|Period", f"{p.valid_from} – {p.valid_until}"),
                    (
                        "强制申报|Mandatory",
                        label("是，直至停用|Yes, until withdrawal" if p.mandatory else "否|No"),
                    ),
                    ("商品编码位数|Code length", p.code_digits or "—"),
                    ("来源|Sources", p.source),
                    ("SHA-256", p.digest),
                ],
            ),
            scope(p.fields),
            table(
                "补充单证|Supporting documents",
                ["类型|Type"],
                [[label(rules.DOCS[x["kind"]])] for x in p.documents],
            ),
            group(
                "复核|Review",
                [
                    ("经办|Prepared by", p.author.user.username),
                    ("核验依据|Basis", p.evidence),
                    ("复核人|Reviewer", p.reviewer.user.username if p.reviewer else ""),
                    ("复核结论|Decision", p.decision),
                    ("停用或替代|Withdrawal or replacement", p.reason),
                ],
            ),
            table(
                "同一规则|All editions",
                ["记录|Rule", "版本|Edition", "状态|State"],
                [
                    [link(x, self.slug), x.edition, state(x.state, self.states)]
                    for x in self.query().filter(code=p.code).order_by("-id")[:20]
                ],
            ),
            notes=[note(CAUTION)],
            extra={**rules.specification(p), "state": p.state, "digest": p.digest},
        )

    @command("plan", "按地区起草|Plan by market", ROUTE, create=True, preview=True, style="primary")
    def plan(self, obj, d):
        return proposal(d)

    @command("new", "新建规则|New rule", NEW, create=True, help=CAUTION)
    def new(self, obj, d):
        rules.validate(d)
        ensure(
            not self.query().filter(code=d["code"], edition=d["edition"]).exists(),
            "同一规则已有此版本。",
        )
        prior = self.query().filter(code=d["code"]).first()
        if prior:
            ensure(
                (prior.jurisdiction, prior.flow) == (d["jurisdiction"], d["flow"]),
                "同一规则的法域与流向不能改变。",
            )
        p = BorderProfile(workspace=self.ws, author=self.req.member, **d)
        return self.add(BorderProfile, "BPR", author=self.req.member, digest=rules.token(p), **d)

    @command(
        "copy",
        "按此版修订|Revise from this edition",
        [text("edition", "新版本|Next edition", 60)],
        preview=True,
    )
    def copy(self, p, d):
        return suggestions("edition", [option(p.code, CAUTION, {**rules.specification(p), **d})])

    @command("edition", "建立新版本|New edition", NEW, help=CAUTION)
    def edition(self, p, d):
        ensure(p.code == d["code"], "修订时请沿用原编号。")
        return self.new(None, d)

    @command(
        "review",
        "复核启用|Review and activate",
        [choice("decision", "结论|Decision", REVIEW), proof()],
        when=lambda p: p.state == "draft",
        roles=LEADS,
    )
    def review(self, p, d):
        independent(self, p)
        ok = d["decision"] == "accept"
        if ok:
            ensure(p.digest == rules.token(p), "原始资料有变。")
            prior = self.query().filter(code=p.code, state="active").first()
            if prior:
                ensure(prior.pk < p.pk, "不可用较早提交的草稿替代当前版本。")
                revise(prior, state="superseded", reason=p.number)
                record_event(self.req, prior, "superseded", replacement=p.number)
        revise(
            p,
            state="active" if ok else "rejected",
            reviewer=self.req.member,
            decision=d["evidence"],
        )

    @command(
        "withdraw",
        "停用该版本|Withdraw rule",
        [proof()],
        when=lambda p: p.state == "active",
        roles=LEADS,
        style="danger",
    )
    def withdraw(self, p, d):
        revise(p, state="withdrawn", reason=d["evidence"])

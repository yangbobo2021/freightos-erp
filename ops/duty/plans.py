# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import LEADS, record_event, revise
from ..boards.base import command, group, label, link, note, page, register, state, table
from ..boards.forms import Lookup, choice, code, day, flag, lines, proof, text
from ..boards.freight import country, currency, ensure
from ..controls.registers import CODES, REVIEW, independent
from ..models import Role
from ..tariff.books import CustomsBoard
from ..tariff.parsing import FLOWS
from . import rules
from .models import DutyPlan

PLANS = "duty-plans"
PEOPLE = (*CustomsBoard.read, Role.FINANCE, Role.ACCOUNTANT)
PLAN = Lookup(
    DutyPlan,
    ("number", "name", "code", "edition", "jurisdiction", "currency"),
    lambda x: f"{x.jurisdiction} · {x.name} · {x.edition} · {x.currency}",
    {"state": "active"},
)


def grid(items):
    return table(
        "适用措施与顺序|Applicable measures",
        [
            "行|Row",
            "顺序|Order",
            "税项|Code",
            "类别|Type",
            "优先级|Priority",
            "税号|Prefix",
            "产地|Origin",
            "程序|Procedure",
            "优惠|Preference",
            "附加条件|Condition",
            "从价基础|Value basis",
            "税率 %|Percent",
            "从量|Specific",
            "单位|Unit",
            "单价|Charge",
            "每|Per",
            "组合|Method",
            "下限|Min",
            "上限|Max",
            "舍入|Rounding",
            "可回收 %|Recoverable %",
            "依据|Evidence",
        ],
        [
            [
                x["line"],
                x["order"],
                x["key"],
                label(rules.KINDS[x["kind"]]),
                x["priority"],
                x["prefix"],
                x["origin"],
                x["procedure"],
                x["preference"],
                x["condition"],
                label(rules.BASES[x["base"]]),
                x["percent"],
                label(rules.WEIGHTS[x["weight"]]),
                x["unit"],
                x["specific"],
                x["divisor"],
                label(rules.OPERATORS[x["operator"]]),
                x["minimum"],
                x["maximum"] or "",
                label(rules.MODES[x["rounding"]]),
                x["recoverable"],
                x["basis"],
            ]
            for x in sorted(items, key=lambda x: (x["order"], -x["priority"], x["line"]))
        ],
    )


@register
class Plans(CustomsBoard):
    slug = PLANS
    model = DutyPlan
    title = "税费方案|Duty schedules"
    noun = "方案|Schedule"
    subtitle = "将当地核实过的规则、条件、计价单位和税项顺序留作估算依据。|Verify the local rules, units, conditions and tax sequence used for estimates."
    read = PEOPLE
    states = CODES
    search = ("number", "code", "edition", "name", "jurisdiction", "currency", "source")
    select = ("author__user", "reviewer__user")
    filters = {"jurisdiction": "jurisdiction", "flow": "flow"}
    columns = [
        "方案|Schedule",
        "名称|Name",
        "法域|Jurisdiction",
        "流向|Flow",
        "版本|Version",
        "币种|Currency",
        "期间|Validity",
        "规则数|Rules",
        "状态|State",
    ]

    def row(self, p):
        return [
            link(p, self.slug),
            p.name,
            p.jurisdiction,
            label(FLOWS[p.flow]),
            p.edition,
            p.currency,
            f"{p.start} → {p.end}",
            len(p.measures),
            state(p.state, CODES),
        ]

    def display(self, p):
        return page(
            group(
                "方案范围|Coverage",
                [
                    ("方案|Schedule", p.name),
                    ("系列|Series", p.code),
                    ("法域|Jurisdiction", p.jurisdiction),
                    ("方向|Flow", label(FLOWS[p.flow])),
                    ("版本|Edition", p.edition),
                    ("币种|Currency", p.currency),
                    ("适用期|Period", f"{p.start} → {p.end}"),
                    ("原始依据|Source", p.source),
                    ("SHA-256", p.digest),
                    ("经办|Prepared", p.author.user.username),
                    ("核验依据|Evidence", p.evidence),
                    ("复核|Reviewed", p.reviewer.user.username if p.reviewer else ""),
                    ("复核依据|Approval", p.decision),
                    ("终止原因|Retirement", p.reason),
                ],
            ),
            grid(p.measures),
            notes=[
                note(
                    "各税项须有适用行，零税额也要有依据。同税项按最高优先级选择，遇并列须重新核实。|Each tax needs a rule, including explicit zeros. Highest priority wins. Resolve any ties."
                )
            ],
            extra=dict(state=p.state, code=p.code, measures=p.measures),
        )

    @command(
        "new",
        "建立税费方案|Create schedule",
        [
            code("code", "系列代码|Schedule ID", 40),
            text("edition", "版本|Edition", 80),
            text("name", "方案名称|Name"),
            country("jurisdiction", "适用法域|Jurisdiction"),
            choice("flow", "方向|Flow", FLOWS),
            currency(),
            day("start", "适用自|From"),
            day("end", "截至|Until"),
            text("source", "法规或监管资料来源|Source", 300),
            lines("measures", "计征规则|Rules", rules.FIELDS, hi=300),
            proof("范围、税率及例外核实|Scope, rates and exceptions"),
        ],
        create=True,
        style="primary",
        help="每项税的同一代码和次序可以配置多行适用条件。不同税项使用不同次序，税率按百分数输入。|Reuse code and sequence for alternatives. Give different taxes distinct sequences. Enter percentages as numbers.",
    )
    def new(self, r, d):
        ensure(d["start"] <= d["end"], "适用日期错误。")
        existing = self.query().filter(code=d["code"])
        ensure(
            not existing.exclude(
                jurisdiction=d["jurisdiction"], flow=d["flow"], currency=d["currency"]
            ).exists(),
            "系列对应其他法域、方向或计征币种。",
        )
        d["measures"] = rules.normalize(d["measures"], d["currency"])
        p = self.add(DutyPlan, "DP", author=self.req.member, digest="", **d)
        p.digest = rules.digest(p)
        p.save(update_fields=["digest"])
        return p

    @command(
        "review",
        "复核方案|Review schedule",
        [
            choice("decision", "决定|Decision", REVIEW),
            flag("replace", "替换同期间原版|Replace the previous edition for this period"),
            proof(),
        ],
        when=lambda r: r.state == "draft",
        roles=LEADS,
        style="primary",
    )
    def review(self, p, d):
        independent(self, p)
        ok = d["decision"] == "accept"
        if ok:
            ensure(p.digest == rules.digest(p), "请核对资料版本。")
            active = self.query().filter(
                state="active", code=p.code, start__lte=p.end, end__gte=p.start
            )
            for old in active:
                ensure(
                    d["replace"] and old.pk < p.pk and old.start == p.start and old.end == p.end,
                    "已占用本期，请核对重叠日期。",
                )
                revise(old, state="superseded", reason=p.number)
                record_event(self.req, old, "supersede", replacement=p.number)
        revise(
            p,
            state="active" if ok else "rejected",
            reviewer=self.req.member,
            decision=d["evidence"],
        )

    @command(
        "retire",
        "停止使用|Retire",
        [proof()],
        roles=LEADS,
        when=lambda r: r.state == "active",
        style="danger",
    )
    def retire(self, p, d):
        revise(p, state="withdrawn", reason=d["evidence"])

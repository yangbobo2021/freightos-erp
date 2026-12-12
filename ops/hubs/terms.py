# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import COMMERCIAL, LEADS, SALES, revise
from ..boards.base import command, external, group, label, link, page, register, state, table
from ..boards.forms import choice, count, day, lines, location, number, proof, ref, text
from ..boards.freight import CATEGORIES, DIRECTIONS, MODES, PARTIES, currency, ensure, money
from ..money import formatted, require_amount
from .common import HubBoard
from .models import HubAgreement, HubRate, SharePartner
from .sharing import BASIS, BURDEN, LOSS, REVIEW, positions, rates

REVIEW_FIELDS = [choice("decision", "决定|Decision", REVIEW), proof("复核依据|Review evidence")]


def verify(board, author):
    ensure(board.req.member.pk != author, "制单和复核须由不同人员负责。")


@register
class Tariffs(HubBoard):
    model = HubAgreement
    slug = "hub-terms"
    title = "枢纽协议|Hub agreements"
    noun = "协议|Agreement"
    subtitle = "按线路约定计费、代垫和分润规则，独立复核后生效。|Agree lane tariffs, costs and profit shares before use."
    read = COMMERCIAL
    write = SALES
    states = {
        "review": "待复核|In review",
        "active": "已生效|Active",
        "rejected": "退回|Rejected",
        "retired": "停用|Retired",
    }
    columns = [
        "协议|Agreement",
        "参考|Reference",
        "客户|Customer",
        "线路|Lane",
        "运输|Mode",
        "到期|Expiry",
        "币种|Currency",
        "状态|State",
    ]
    search = ("number", "label", "origin", "destination", "client__name", "partners__agent__name")
    filters = {"customer": ("client_id", "partners__agent_id")}
    select = ("client", "author__user", "reviewer__user")

    def row(self, r):
        return [
            link(r, self.slug),
            r.label,
            external(r.client, "customers", "name") if r.client_id else "*",
            f"{r.origin} → {r.destination}",
            label(MODES[r.mode]),
            str(r.expiry),
            r.currency,
            state(r.state, self.states),
        ]

    def display(self, r):
        return page(
            group(
                "适用条件|Coverage",
                [
                    ("参考|Reference", r.label),
                    ("客户|Client", r.client.name if r.client else "*"),
                    ("线路|Route", f"{r.origin} → {r.destination}"),
                    ("运输|Mode", label(MODES[r.mode])),
                    ("方向|Trade", label(DIRECTIONS[r.direction])),
                    ("货类|Category", label(CATEGORIES[r.category]) if r.category else "*"),
                    ("有效期|Validity", f"{r.valid} → {r.expiry}"),
                    ("币种|Currency", r.currency),
                    ("亏损承担|Losses", label(LOSS[r.loss])),
                    ("经办|Prepared", r.author.user.username),
                    ("协议凭据|Mandate", r.evidence),
                    ("复核|Reviewer", r.reviewer.user.username if r.reviewer else ""),
                    ("决定依据|Review evidence", r.decision),
                    ("停用|Retirement", r.reason),
                ],
            ),
            table(
                "参与分配|Participants",
                ["参与方|Party", "万分比|Basis points"],
                [[n if i else label("本公司|Our firm"), v] for i, n, v in positions(r)],
            ),
            table(
                "服务价目|Rates",
                [
                    "项目|Service",
                    "服务方|Service by",
                    "费用承担|Charged to",
                    "承担代理|Agent",
                    "计量|Units",
                    "单价|Rate",
                    "最低|Minimum",
                ],
                [
                    [
                        v.name,
                        v.provider.name if v.provider else "",
                        label(BURDEN[v.account]),
                        v.bearer.name if v.bearer else "",
                        label(BASIS[v.basis]),
                        str(v.rate),
                        formatted(v.minimum, r.currency),
                    ]
                    for v in rates(r)
                ],
            ),
        )

    @command(
        "new",
        "起草枢纽协议|Draft agreement",
        [
            text("label", "协议版本号|Contract reference", 100),
            ref("client", "指定客户|Specific customer", PARTIES, False),
            location("origin", "起点|Origin"),
            location("destination", "终点|Destination"),
            choice("direction", "业务方向|Direction", DIRECTIONS),
            choice("mode", "运输|Mode", MODES),
            choice("category", "适用货类|Category", CATEGORIES, required=False),
            day("valid", "起始日|Valid from"),
            day("expiry", "截止日|Through"),
            currency(),
            choice("loss", "分亏约定|Loss rule", LOSS, default="weight"),
            lines(
                "partners",
                "参与代理及分润|Participating agents",
                [
                    ref("agent", "代理|Agent", PARTIES),
                    count("points", "万分比|Basis points", 0, 10000),
                ],
                hint="股份合计以一万为限，剩余部分归本公司。|Remaining share up to 10,000 bps belongs to the company.",
            ),
            lines(
                "rates",
                "服务价目|Service fees",
                [
                    text("name", "收费项目|Item", 100),
                    choice("account", "归属|Allocation", BURDEN),
                    ref("provider", "服务代理|Service provider", PARTIES, False),
                    ref("bearer", "指定承担代理|Charge to agent", PARTIES, False),
                    choice("basis", "按量方式|Units", BASIS),
                    number("rate", "费率|Rate", 0, places=6),
                    money("minimum", "最低费用|Minimum", lo=0, default="0"),
                ],
                hint="客户应收行不填服务代理。每项成本均需指定服务代理，仅代理承担时指定承担代理。|Leave the provider blank for revenue. All costs need a provider. Name the liable agent for agent expenses.",
            ),
            proof("协议依据|Authority"),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        ensure(not self.query().filter(label=d["label"]).exists(), "协议版本号已存在。")
        ensure(d["valid"] <= d["expiry"], "请核对生效区间。")
        agents = d.pop("partners")
        fees = d.pop("rates")
        ids = {a["agent"].pk for a in agents}
        ensure(
            len(ids) == len(agents) and sum(a["points"] for a in agents) <= 10000,
            "请合并重复代理，份额合计不得超过一万。",
        )
        ensure(any(v["account"] == "income" for v in fees), "请指定至少一项客户收入。")
        ensure(len({v["name"] for v in fees}) == len(fees), "收费项目不可重复。")
        for v in fees:
            require_amount(v["minimum"], d["currency"], positive=False)
            ensure(v["minimum"] or v["rate"], "请登记费率或最低收费。")
            if v["account"] == "income":
                ensure(
                    not v["provider"] and v["basis"] != "visit",
                    "客户应收不能指定服务代理或其作业站数。",
                )
            else:
                ensure(v["provider"] and v["provider"].pk in ids, "成本须指定参与服务的代理。")
            if v["account"] == "agent":
                ensure(v["bearer"] and v["bearer"].pk in ids, "请指定承担费用的参与代理。")
            else:
                ensure(not v["bearer"], "该项费用不需要指定承担代理。")
        t = self.add(HubAgreement, "HA", author=self.req.member, **d)
        for a in agents:
            self.add(SharePartner, terms=t, **a)
        for v in fees:
            self.add(HubRate, terms=t, **v)
        return t

    @command(
        "review",
        "复核协议|Review agreement",
        REVIEW_FIELDS,
        roles=LEADS,
        when=lambda r: r.state == "review",
        style="primary",
    )
    def review(self, r, d):
        verify(self, r.author_id)
        revise(
            r,
            state="active" if d["decision"] == "approve" else "rejected",
            reviewer=self.req.member,
            decision=d["evidence"],
        )

    @command(
        "retire",
        "停用协议|Retire agreement",
        [proof()],
        roles=LEADS,
        when=lambda r: r.state == "active",
    )
    def retire(self, r, d):
        revise(r, state="retired", reason=d["evidence"])

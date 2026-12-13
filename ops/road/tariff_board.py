# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import FINANCE, LEADS, revise
from ..boards.base import command, external, group, label, link, page, register, state, table
from ..boards.forms import Lookup, choice, code, count, day, flag, lines, number, proof, ref, text
from ..boards.freight import CATEGORIES, PARTIES, currency, money
from ..controls.registers import CODES, REVIEW
from ..models import Role
from ..money import formatted
from . import cartage, places, quotation
from . import common as c
from . import hauling as a
from .models import Fleet, RoadTariff

WRITE = (*FINANCE, Role.PRICING)
READ = (*WRITE, Role.AUDITOR)
REVIEW_FIELDS = [choice("decision", "复核决定|Decision", REVIEW), proof()]
ITEM = [
    code("code", "费用代码|Charge code", 24),
    text("label", "名称|Description", 100),
    choice("basis", "计量口径|Measure", a.MEASURES),
    number("free", "免费量|Free units", 0, default="0"),
    number("step", "每档计量|Increment", "0.000001", places=6, default="1"),
    number("rate", "每档单价或百分比|Unit price or percent", 0, places=6),
    count("threshold", "首段档数|First tier increments", required=False),
    number("excess", "超额每档单价|Excess price", 0, places=6, required=False),
    money("floor", "发生时最低额|Floor when used", 0, default="0"),
    money("cap", "发生时最高额|Cap when used", required=False),
    choice("clock", "等候或在场起算点|Site time starts", a.CLOCK, default="arrive"),
    choice("partial", "等候或在场不足分钟|Site time rounding", a.PARTIAL, default="complete"),
    flag("freight", "基础运输费计入燃油附加费基数|Include eligible haulage in fuel basis", True),
]
FORM = [
    code("reference", "合同号及版次|Reference and edition", 120),
    choice("side", "计费对象|Scope", a.SIDE),
    ref("party", "合同往来方|Account", PARTIES),
    ref(
        "fleet",
        "整趟适用车队|Fleet for settlements",
        Lookup(
            Fleet,
            ("number", "code", "name"),
            lambda r: r.code + " · " + r.name,
            {"state": "active"},
        ),
        False,
    ),
    ref("driver", "单独结算的签约司机|Independent driver", c.DRIVER, False),
    day("start", "生效日|Valid from"),
    day("end", "截止日（含）|Through"),
    currency(),
    money("minimum", "每次结算保底|Minimum", 0, default="0"),
    choice("documents", "每批交接凭据|Evidence per batch", a.DOCS, default="record"),
    count("priority", "匹配优先级 · 高优先|Priority · highest wins", 1, 999, default=100),
    ref("loading", "限定起点|Origin filter", places.LOCATIONS, False),
    ref("unloading", "限定终点|Destination filter", places.LOCATIONS, False),
    choice("vehicle", "限定动力车型|Power unit", c.POWER, required=False),
    choice("kind", "对客限定委托类型|Customer service", cartage.KINDS, required=False),
    choice("category", "对客限定货类|Customer cargo", CATEGORIES, required=False),
    lines("terms", "费用条款|Charges", ITEM, hi=40),
    proof("合同及核实依据|Contract and authority"),
]


def terms(items):
    return table(
        "收费明细|Tariff details",
        [
            "代码|Code",
            "名称|Description",
            "口径|Measure",
            "免费|Free",
            "步长|Step",
            "单价|Rate",
            "首段|Tier",
            "超额|Excess",
            "最低|Minimum",
            "封顶|Maximum",
            "起算点|Site clock",
            "舍入|Rounding",
            "燃油基数|Fuel basis",
        ],
        [
            [
                x["code"],
                x["label"],
                label(a.MEASURES[x["basis"]]),
                x["free"],
                x["step"],
                x["rate"],
                x["threshold"] or "",
                x["excess"] or "",
                x["floor"],
                x["cap"] or "",
                label(a.CLOCK[x["clock"]]) if x["basis"] in ("wait", "dwell") else "",
                label(a.PARTIAL[x["partial"]]) if x["basis"] in ("wait", "dwell") else "",
                "✓" if x["basis"] in a.LINEHAUL and x["freight"] else "",
            ]
            for x in items
        ],
    )


@register
class RoadPricing(c.RoadBoard):
    model = RoadTariff
    slug = a.TARIFFS
    title = "公路合同运价|Road contracts"
    subtitle = "按线路、车辆、客户和履约方核对阶梯价、等候及附加费。|Match tariffs for haulage, waiting and accessorials."
    noun = "公路合同价|Road tariff"
    read = READ
    write = WRITE
    states = CODES
    select = ("party", "driver", "fleet", "author__user", "reviewer__user", "loading", "unloading")
    search = (
        "number",
        "reference",
        "party__name",
        "driver__code",
        "fleet__code",
        "loading__code",
        "unloading__code",
    )
    filters = {"customer": "party_id", "fleet": "fleet_id", "driver": "driver_id", "side": "side"}
    columns = [
        "合同价|Contract",
        "对象|Scope",
        "往来方|Party",
        "优先级|Priority",
        "币种|Currency",
        "生效|From",
        "截止|End",
        "状态|State",
    ]

    def row(self, r):
        return [
            link(r, self.slug, "reference", r.number),
            label(a.SIDE[r.side]),
            r.party.name,
            r.priority,
            r.currency,
            r.start.isoformat(),
            r.end.isoformat(),
            state(r.state, self.states),
        ]

    def display(self, r):
        return page(
            group(
                "适用范围|Applicability",
                [
                    ("合同|Contract", r.reference),
                    ("计费对象|Scope", label(a.SIDE[r.side])),
                    ("往来方|Party", external(r.party, "customers", "name")),
                    ("车队|Fleet", r.fleet.code if r.fleet_id else ""),
                    ("签约司机|Driver", r.driver.name if r.driver_id else ""),
                    ("起点|Origin", r.loading.code if r.loading_id else "—"),
                    ("终点|Destination", r.unloading.code if r.unloading_id else "—"),
                    ("车型|Vehicle", label(c.POWER[r.vehicle]) if r.vehicle else ""),
                    ("委托|Service", label(cartage.KINDS[r.kind]) if r.kind else ""),
                    ("货类|Cargo", label(CATEGORIES[r.category]) if r.category else ""),
                    ("时段|Period", r.start.isoformat() + " → " + r.end.isoformat()),
                    ("优先级|Priority", r.priority),
                    ("保底|Minimum", r.currency + " " + formatted(r.minimum, r.currency)),
                    ("凭据要求|Evidence", label(a.DOCS[r.documents])),
                ],
            ),
            terms(r.terms),
            group(
                "核准|Review",
                [
                    ("编制|Created by", r.author.user.username),
                    ("合同依据|Source", r.evidence),
                    ("复核|Reviewed by", r.reviewer.user.username if r.reviewer_id else ""),
                    ("决定|Decision", r.decision),
                    ("停用|Retirement", r.reason),
                ],
            ),
            extra=dict(state=r.state),
        )

    @command(
        "new",
        "登记公路合同价|Add road rates",
        FORM,
        create=True,
        style="primary",
        help="对客选客户，外协选车队及合同方，独立结算司机另选本人和指定收款方。等候逐站扣除免费量。|Choose the customer, contracted fleet or independent driver and counterparty. Free waiting units apply per stop.",
    )
    def new(self, r, d):
        return a.submit(self, d)

    @command(
        "review",
        "核准费率|Review tariff",
        REVIEW_FIELDS,
        roles=LEADS,
        style="primary",
        when=lambda r: r.state == "draft",
    )
    def review(self, r, d):
        a.review(self, r, d)

    @command(
        "retire",
        "停用费率|Retire tariff",
        [proof()],
        roles=LEADS,
        style="danger",
        when=lambda r: r.state == "active",
    )
    def retire(self, r, d):
        revise(r, state="withdrawn", reason=d["evidence"])

    @command(
        "calculate",
        "匹配并测算运价|Match and rate",
        quotation.SCOPE,
        create=True,
        preview=True,
        style="ai",
        help=quotation.HELP,
    )
    def calculate(self, r, d):
        return quotation.compare(d)

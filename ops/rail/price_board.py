# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Commercial terms and agreed suspensions for rail equipment."""

from ..access import FINANCE, LEADS
from ..boards.base import (
    command,
    external,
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
from ..boards.forms import (
    Lookup,
    choice,
    code,
    count,
    day,
    flag,
    instant,
    lines,
    number,
    proof,
    ref,
    text,
)
from ..boards.freight import PARTIES, currency, money
from ..contracts.offices import CALENDAR
from ..models import Role
from . import common as c
from . import pricing as p
from . import railclock, stays
from .models import RailStay, RailTariff, RailWaiver

WRITE = (*FINANCE, Role.PRICING)
READ = (*WRITE, Role.AUDITOR)
CHECK = ("author__user", "reviewer__user")
TERMS = [
    count("step", "累计步长 分钟|Elapsed minutes per unit", 1, 43200, required=False),
    text("cut", "本站切日时刻 HH:MM|Day cutoff HH:MM", 5, default="00:00"),
    choice("first", "首日|First service day", p.FIRST, default="current"),
    choice("free_days", "免期用日|Free days", p.DAYS, default="calendar"),
    choice("charge_days", "计费用日|Billable days", p.DAYS, default="calendar"),
    choice("rounding", "不完整末期|Last partial period", p.ROUNDING, default="start"),
    flag("pause", "调入请求至实际送达暂停|Pause from order-in to placement"),
    money("floor", "发生时最低额|Minimum when charged", 0, default="0"),
    money("cap", "发生时最高额|Maximum when charged", required=False),
    flag("pool", "账期内可转移未用免费量|Pool unused credits within statement"),
]
RATE = number("rate", "单价|Unit rate", "0.000001", places=6)
SETUP = [
    ref("station", "计费站点|Station", c.STATION),
    ref("operator", "办理企业|Operator", PARTIES),
    ref("party", "账单往来方|Billing party", PARTIES),
    text("agreement", "合同及版本|Agreement and edition", 160),
    choice("direction", "方向|Side", p.DIRECTION),
    choice("service", "收费项目|Fee", p.SERVICES),
    choice("purpose", "作业类型|Operation", stays.PURPOSES),
    choice("equipment", "设备范围|Equipment", p.EQUIPMENT),
    day("start", "起始服务日|Effective from"),
    day("end", "末次服务日|Through"),
    currency(),
    choice("allocation", "同车分摊|Shared allocation", p.SHARES, default="gross"),
    choice("trigger", "起算依据|Start counting", p.TRIGGERS, default="placed"),
    choice("method", "计时方式|Clock", p.METHODS),
    ref("calendar", "作业日日历|Working calendar", CALENDAR, False),
    count("free", "免费单位数|Free units", 0, 3660, default=0),
    *TERMS,
    lines(
        "tiers",
        "计费分档|Tiers",
        [
            count(
                "through", "累计截止单位，末档留空|Through unit, last tier blank", required=False
            ),
            RATE,
        ],
        hi=40,
    ),
    lines(
        "charges",
        "核准杂费|Approved extras",
        [
            code("code", "代码|Code", 24),
            choice("kind", "项目|Charge", p.EXTRAS),
            text("unit", "计量单位|Unit", 32),
            RATE,
        ],
        lo=0,
        hi=40,
        default=[],
    ),
    proof("合同依据|Contract evidence"),
]


def stay_name(s):
    return " · ".join([s.number, s.facts["device"], s.station.code, c.here(s.station, s.placed)])


def applicable(q, req, t):
    return (
        q.filter(
            station=t.station,
            operator=t.operator,
            purpose=t.purpose,
            box__isnull=t.equipment == "wagon",
        )
        .exclude(state="void")
        .select_related("station")
    )


STAY = ref(
    "stay",
    "在站记录|Placement",
    Lookup(
        RailStay,
        ("number", "reference", "wagon__serial", "box__code", "shares__order__number"),
        stay_name,
        applicable,
    ),
)
HELP = "合同按本站实际送达日适用。累计时长填步长，本地切日按站点时区，末档截止留空。|Use local placement date. For elapsed time supply a step. Day cutoffs follow station time. Leave the final tier unbounded."


def details(t):
    return group(
        "计费依据|Terms",
        [
            ("合同版本|Agreement", t.agreement),
            ("站点|Station", c.station(t.station)),
            ("站点时区|Time zone", t.station.zone),
            ("办理企业|Operator", external(t.operator, "customers", "name")),
            ("往来方|Party", external(t.party, "customers", "name")),
            ("方向|Side", label(p.DIRECTION[t.direction])),
            ("费用|Fee", label(p.SERVICES[t.service])),
            ("作业|Operation", label(stays.PURPOSES[t.purpose])),
            ("设备|Equipment", label(p.EQUIPMENT[t.equipment])),
            ("币种|Currency", t.currency),
            ("生效日|From", t.start),
            ("末日|Through", t.end),
            ("起算|Trigger", label(p.TRIGGERS[t.trigger])),
            ("时钟|Clock", label(p.METHODS[t.method])),
            ("免费单位|Free units", t.free),
            ("分摊|Allocation", label(p.SHARES[t.allocation])),
            ("作业日历|Calendar", link(t.calendar, "calendars", "code") if t.calendar_id else ""),
            *[
                (f.label, label(f.options[t.terms[f.key]]) if f.options else t.terms[f.key])
                for f in TERMS
                if f.key
                not in (
                    ("first", "cut", "free_days", "charge_days")
                    if t.method == "elapsed"
                    else ("step",)
                )
            ],
        ],
    )


def breakdown(info):
    return [
        group(
            "计费明细|Calculation",
            [
                ("服务日|Service day", info["date"]),
                ("开始|From", stamp(info["start"])),
                ("截止|Until", stamp(info["end"])),
                ("用去免费量|Free units used", info["free_used"]),
                ("可计时段开始|First chargeable period starts", stamp(info["exposure"])),
                ("扣除停计后秒数|Total active seconds", info["active_seconds"]),
                ("超免单位|Debits", info["debits"]),
                ("另抵扣|Credits", info["credits"]),
                ("计费单位|Net units", info["units"]),
                ("分档小计|Subtotal", info["subtotal"]),
                ("限额后|After limits", info["total"]),
            ],
        ),
        table(
            "分档计算|Tier calculation",
            ["始|First", "终|Last", "量|Units", "单价|Rate", "金额|Amount"],
            [[x[k] for k in ("first", "last", "units", "rate", "amount")] for x in info["tiers"]],
        ),
        table(
            "停计依据|Exclusions",
            ["起始|Start", "截止|End", "来源|Source"],
            [[stamp(x["start"]), stamp(x["end"]), x["source"]] for x in info["suspended"]],
        ),
        table(
            "逐日计量|Daily use",
            ["当地作业日|Local day", "起始|From", "截止|Until", "整分钟|Whole min", "归属|Status"],
            [
                [
                    x["day"],
                    stamp(x["start"]),
                    stamp(x["end"]),
                    x["minutes"],
                    label(railclock.FLAGS[x["status"]]),
                ]
                for x in info["rows"]
            ],
        ),
    ]


def estimate(t, r, d):
    data = p.preview(t, r, d["until"])
    results = breakdown(data)
    if "prediction" in data:
        forecast = data["prediction"]
        results.insert(
            0,
            group(
                "相似记录推算|Estimate from similar stays",
                [
                    ("历史样本|Samples", forecast["count"]),
                    ("预计关注时刻|Watch at", stamp(forecast["at"])),
                    ("届时估算|Projected total", forecast["total"] + " " + t.currency),
                ],
            ),
        )
    warnings = []
    if r.waivers.filter(tariff=t, state="draft").exists():
        warnings.append(note("待核准的停计未扣除。|Unapproved suspensions are excluded.", "warn"))
    result = "按已核交还|Verified release" if data["actual"] else "在站估算|Open estimate"
    return suggestions(
        "",
        [option(data["total"] + " " + t.currency, result, data, results)],
        "未含另行服务和账期抵扣。按合同单独核实收费依据。|Before additional services and period credits. Verify charging authority.",
        warnings,
    )


@register
class Tariffs(c.RailBoard):
    slug = p.RATES
    read = READ
    write = WRITE
    states = p.STATES
    title = "铁路站点费率|Rail station tariffs"
    subtitle = "按送达日及合同试算在站费用、免期和停计。|Estimate station fees, free time and approved suspensions."
    noun = "收费合同|Tariff"
    model = RailTariff
    select = ("operator", "party", "station", "calendar", *CHECK)
    filters = {"customer": ("party_id", "operator_id"), "station": "station_id"}
    search = (
        "number",
        "party__name",
        "agreement",
        "station__code",
        "station__name",
        "operator__name",
    )
    columns = [
        "合同|Tariff",
        "站点|Station",
        "往来方|Party",
        "方向|Side",
        "服务|Fee",
        "币种|Currency",
        "生效|From",
        "进度|Status",
    ]

    def row(self, t):
        return [
            link(t, self.slug),
            c.station(t.station),
            t.party.name,
            label(p.DIRECTION[t.direction]),
            label(p.SERVICES[t.service]),
            t.currency,
            t.start,
            state(t.state, self.states),
        ]

    def display(self, t):
        return page(
            details(t),
            table(
                "计费分档|Tiers",
                ["累计至|Through", "单价|Rate"],
                [[v["through"] or "∞", v["rate"]] for v in t.tiers],
            ),
            table(
                "杂费|Additional services",
                ["代码|Code", "项目|Item", "单位|Unit", "单价|Rate"],
                [[v["code"], label(p.EXTRAS[v["kind"]]), v["unit"], v["rate"]] for v in t.charges],
            ),
            c.decisions(t),
            table(
                "停计记录|Suspensions",
                ["编号|ID", "在站记录|Stay", "开始|Start", "截止|End", "状态|Status"],
                [
                    [
                        link(w, p.WAIVERS),
                        link(w.stay, stays.SLUG),
                        stamp(w.start),
                        stamp(w.end),
                        state(w.state, p.STATES),
                    ]
                    for w in t.waivers.select_related("stay").order_by("-pk")[:100]
                ],
            ),
            extra=dict(state=t.state, tariff=p.freeze(t)),
        )

    @command(
        "new", "新建站点费率|New station tariff", SETUP, create=True, style="primary", help=HELP
    )
    def create(self, t, d):
        return p.create(self, d, [f.key for f in TERMS])

    @command(
        "review",
        "核准站点费率|Verify terms",
        c.DECISION,
        roles=LEADS,
        when=c.pending,
        style="primary",
    )
    def review(self, t, d):
        p.review(self, t, d)

    @command(
        "estimate",
        "试算在站费用|Estimate charges",
        [STAY, instant("until", "在站试算截止|As of for open stay", False)],
        roles=READ,
        when=c.approved,
        style="ai",
        preview=True,
    )
    def estimate(self, t, d):
        return estimate(t, d["stay"], d)

    @command(
        "exclude",
        "申请停计|Request suspension",
        [
            STAY,
            instant("start", "开始|From"),
            instant("end", "截止|To"),
            choice("cause", "事由|Cause", p.CAUSES),
            code("reference", "核准依据编号|Authority reference", 100),
            proof(),
        ],
        when=c.approved,
    )
    def exclude(self, t, d):
        return p.exclude(self, t, d)

    @command(
        "retire", "停用站点费率|Retire", [proof()], roles=LEADS, when=c.approved, style="danger"
    )
    def retire(self, t, d):
        p.retire(self, t, d)


@register
class Suspensions(c.RailBoard):
    slug = p.WAIVERS
    model = RailWaiver
    read = READ
    write = WRITE
    states = p.STATES
    title = "铁路费用停计|Rail suspensions"
    subtitle = "按约定及服务期间独立核实应扣时段。|Review off-clock intervals under each agreement."
    noun = "停计|Suspension"
    select = ("stay", "tariff__party", *CHECK)
    filters = {
        "customer": "tariff__party_id",
        "shipment": "stay__shares__order__shipment_id",
        "stay": "stay_id",
        "tariff": "tariff_id",
        "container": "stay__box_id",
    }
    search = (
        "number",
        "tariff__number",
        "tariff__party__name",
        "reference",
        "stay__number",
        "stay__wagon__serial",
        "stay__box__code",
    )
    columns = [
        "编号|ID",
        "合同|Tariff",
        "在站记录|Stay",
        "往来方|Party",
        "起始|Start",
        "截止|End",
        "进度|Status",
    ]

    def row(self, w):
        return [
            link(w, self.slug),
            link(w.tariff, p.RATES),
            link(w.stay, stays.SLUG),
            w.tariff.party.name,
            stamp(w.start),
            stamp(w.end),
            state(w.state, self.states),
        ]

    def display(self, w):
        return page(
            group(
                "停计依据|Suspension",
                [
                    ("合同|Tariff", link(w.tariff, p.RATES)),
                    ("往来方|Party", external(w.tariff.party, "customers", "name")),
                    ("占用|Stay", link(w.stay, stays.SLUG)),
                    ("设备|Equipment", w.stay.facts["device"]),
                    ("开始|From", stamp(w.start)),
                    ("截止|To", stamp(w.end)),
                    ("事由|Cause", label(p.CAUSES[w.cause])),
                    ("凭证|Reference", w.reference),
                ],
            ),
            c.decisions(w),
            extra=dict(state=w.state),
        )

    @command(
        "review",
        "核准停计|Verify suspension",
        c.DECISION,
        roles=LEADS,
        when=c.pending,
        style="primary",
    )
    def review(self, w, d):
        p.verify(self, w, d)

    @command(
        "withdraw",
        "撤销停计|Withdraw",
        [proof()],
        roles=LEADS,
        when=lambda w: w.state in p.PENDING,
        style="danger",
    )
    def withdraw(self, w, d):
        p.withdraw(self, w, d)

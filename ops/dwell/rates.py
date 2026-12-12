# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Versioned event definitions and charge-day tiers for each contract."""

from ..access import COMMERCIAL, LEADS, revise
from ..boards.base import Board, command, external, group, label, link, page, register, state, table
from ..boards.forms import Lookup, choice, count, day, flag, lines, location, proof, ref, text
from ..boards.freight import PARTIES, currency, ensure, money
from ..contracts.offices import CALENDAR
from ..models import Role
from ..money import require_amount
from ..movement import CONTAINERS
from ..sea.loads import STATUS
from .models import DwellTariff

AUTHORS = (*LEADS, Role.FINANCE, Role.PRICING, Role.ACCOUNTANT)
FLOW = {"export": "起运地|Origin", "import": "目的地|Destination"}
KINDS = {
    "storage": "堆存|Storage",
    "demurrage": "场内滞期|Demurrage",
    "detention": "场外滞箱|Detention",
    "combined": "场内外合计|Combined",
}
DAYS = {"calendar": "自然日|Calendar days", "working": "工作日|Working days"}
STATES = {
    "review": "待复核|In review",
    "active": "已生效|Approved",
    "returned": "已退回|Rejected",
    "retired": "已停用|Retired",
}
REGIMES = {
    "contract": "按已核实合同|Contract",
    "fmc": "美国承运人或码头|US carrier or MTO",
    "nvocc": "美国无船承运人|US NVOCC",
}
MATRIX = {
    "export": {
        "storage": ("gated", "aboard"),
        "demurrage": ("gated", "aboard"),
        "detention": ("open", "gated"),
        "combined": ("open", "aboard"),
    },
    "import": {
        "storage": ("landed", "out"),
        "demurrage": ("landed", "out"),
        "detention": ("out", "returned"),
        "combined": ("landed", "returned"),
    },
}
EVENTS = {
    **STATUS,
    "open": "提取空箱|Empty pickup",
    "available": "可提箱日|Availability",
    "earliest": "最早还重日|Earliest return",
    "contract": "约定独立凭据|Other documented event",
}
SEGMENT = "time-tariffs"
FILE = "container-fees"
RATES = Lookup(
    DwellTariff,
    ("number", "agreement", "rule", "location", "carrier", "party__name"),
    lambda x: (
        f"{x.number} · {x.agreement} · {x.location} · {KINDS[x.kind].split('|')[0]} · {x.currency}"
    ),
    {"state": "active"},
)


def validate_steps(d):
    result = []
    prior = 0
    for n, x in enumerate(d["steps"], 1):
        until = x["until"]
        ensure(
            until > prior if n < len(d["steps"]) else until == 0,
            "计费天数应严格递增，最末一档的上限填零。",
        )
        prior = until
        value = require_amount(x["rate"], d["currency"])
        result.append(dict(until=until, rate=str(value)))
    return result


def timing(t):
    def event(name, include):
        a, b = EVENTS[name].split("|")
        return label(
            [
                a + (" · 含" if include else " · 不含"),
                b + (" · inclusive" if include else " · exclusive"),
            ]
        )

    return group(
        "起算与工作日|Counting days",
        [
            ("起点|Starts", event(t.start_event, t.include_start)),
            ("终点|Ends", event(t.stop_event, t.include_end)),
            ("免费天数|Free days", t.free),
            ("免费期|Free basis", label(DAYS[t.free_days])),
            ("收费期|Charge basis", label(DAYS[t.charge_days])),
            ("日历|Calendar", link(t.calendar, "calendars", "code", t.calendar.zone)),
        ],
    )


def bands(t):
    return table(
        "免费期之后的阶梯|Tiers after free time",
        ["收费第几天起|From day", "至第几天|Through", "每日单价|Daily rate", "币种|Currency"],
        [
            [(t.steps[n - 1]["until"] if n else 0) + 1, x["until"] or "∞", x["rate"], t.currency]
            for n, x in enumerate(t.steps)
        ],
    )


@register
class Tariffs(Board):
    read = COMMERCIAL
    write = AUTHORS
    module = "ocean"
    slug = SEGMENT
    model = DwellTariff
    states = STATES
    title = "用箱与堆存费率|Dwell tariffs"
    subtitle = (
        "设置进出口计时节点、免费期和分阶日费|Origin and destination events, free days and tiers"
    )
    noun = "费率|Tariff"
    search = ("number", "rule", "agreement", "location", "equipment", "party__name", "carrier")
    filters = {"customer": "party_id", "kind": "kind", "flow": "flow", "calendar": "calendar_id"}
    select = ("calendar", "party", "author__user", "reviewer__user")
    columns = (
        "合同|Agreement",
        "地点|Location",
        "方向|Flow",
        "费用|Type",
        "箱型|Equipment",
        "免费天数|Free days",
        "币种|Currency",
        "生效期|Effective",
        "状态|State",
    )

    def row(self, t):
        return [
            link(t, self.slug, "agreement", t.number),
            t.location,
            label(FLOW[t.flow]),
            label(KINDS[t.kind]),
            t.equipment or "*",
            t.free,
            t.currency,
            f"{t.start} — {t.end}",
            state(t.state, STATES),
        ]

    def display(self, t):
        return page(
            group(
                "约定条件|Agreement",
                [
                    ("合同或公示编号|Tariff reference", t.agreement),
                    ("条款|Rule", t.rule),
                    ("适用起日|From", t.start),
                    ("适用截止|Through", t.end),
                    ("收费类别|Fee", label(KINDS[t.kind])),
                    ("方向|Flow", label(FLOW[t.flow])),
                    ("地点|Location", t.location),
                    ("限定承运人|Carrier", t.carrier),
                    ("限定箱型|Equipment", t.equipment),
                    (
                        "限定往来单位|Party",
                        external(t.party, "customers", "name") if t.party else "",
                    ),
                    ("依据|Evidence", t.source),
                    ("交审人|Submitted by", t.author.user.username),
                    ("审核人|Reviewer", t.reviewer.user.username if t.reviewer_id else ""),
                    ("审核意见|Review", t.review),
                    ("停用原因|Retirement", t.withdrawal),
                ],
            ),
            timing(t),
            bands(t),
            extra=dict(state=t.state, steps=t.steps, start=t.start_event, stop=t.stop_event),
        )

    @command(
        "new",
        "新建用箱费率|New dwell tariff",
        [
            text("agreement", "合同或公示编号|Agreement or tariff"),
            text("rule", "条款号与版本|Rule and version", 160),
            day("start", "适用起日|Valid from"),
            day("end", "适用截止|Valid through"),
            choice("flow", "起运或目的段|Flow", FLOW),
            location("location", "作业地点|Location"),
            ref("calendar", "所在地作业日历|Local calendar", CALENDAR),
            text("carrier", "限定承运人|Carrier restriction", 100, False),
            choice(
                "equipment",
                "限定箱型|Equipment restriction",
                {k: k for k in CONTAINERS},
                required=False,
            ),
            ref("party", "限定往来单位|Party limit", PARTIES, False),
            choice("kind", "费用类别|Fee", KINDS),
            currency(),
            choice(
                "start_event",
                "起算依据|From",
                {
                    "standard": "按交接节点|Movement event",
                    "available": EVENTS["available"],
                    "earliest": EVENTS["earliest"],
                    "contract": EVENTS["contract"],
                },
                default="standard",
            ),
            choice(
                "stop_event",
                "截止依据|Through",
                {"standard": "按交接节点|Movement event", "contract": EVENTS["contract"]},
                default="standard",
            ),
            flag("include_start", "首日计入|Include first day", True),
            flag("include_end", "末日计入|Include last day", True),
            count("free", "免费天数|Free days", 0, 365),
            choice("free_days", "免费期口径|Free days basis", DAYS, default="calendar"),
            choice("charge_days", "计费天口径|Charged days basis", DAYS, default="calendar"),
            lines(
                "steps",
                "免费期后分阶计价|Charge tiers",
                [
                    count(
                        "until",
                        "收费第几日止，末档填 0|Through paid day, final tier 0",
                        0,
                        36500,
                        default=0,
                    ),
                    money("rate", "每箱日费|Daily rate"),
                ],
            ),
            proof("实际费率与条款依据|Contract evidence"),
        ],
        create=True,
        style="primary",
        help="默认按实际提空、进场、装船、卸船、提离和还空计时。特殊起止点须另录合同认可的依据。|Uses physical equipment events by default. Alternative start or end dates require separate evidence.",
    )
    def new(self, t, d):
        ensure(d["location"][:2] == d["calendar"].country, "工作日历地区与作业地点不符。")
        ensure(d["start"] <= d["end"], "请核对合同适用期。")
        if d["start_event"] in ("available", "earliest"):
            ensure(
                (d["start_event"] == "available") == (d["flow"] == "import"),
                "可提日适用目的地，最早还重日适用起运地。",
            )
        for key, default in zip(
            ("start_event", "stop_event"), MATRIX[d["flow"]][d["kind"]], strict=True
        ):
            if d[key] == "standard":
                d[key] = default
        d["steps"] = validate_steps(d)
        return self.add(DwellTariff, "FT", source=d.pop("evidence"), author=self.req.member, **d)

    @command(
        "review",
        "复核费率|Review tariff",
        [
            choice(
                "decision",
                "决定|Decision",
                {"active": STATES["active"], "returned": STATES["returned"]},
            ),
            proof("核价依据|Review evidence"),
        ],
        roles=LEADS,
        when=lambda t: t.state == "review",
        style="primary",
    )
    def review(self, t, d):
        ensure(self.req.member.pk != t.author_id, "请由另一名负责人复核。")
        if d["decision"] == "active":
            key = {
                k: getattr(t, k)
                for k in (
                    "agreement",
                    "rule",
                    "carrier",
                    "equipment",
                    "kind",
                    "flow",
                    "location",
                    "party",
                )
            }
            ensure(
                not DwellTariff.objects.filter(
                    workspace=self.ws, state="active", start__lte=t.end, end__gte=t.start, **key
                ).exists(),
                "同一适用范围和条款已有有效版本。",
            )
        revise(t, state=d["decision"], reviewer=self.req.member, review=d["evidence"])

    @command(
        "retire",
        "停用费率|Retire tariff",
        [proof("停用依据|Retirement evidence")],
        when=lambda t: t.state == "active",
        roles=LEADS,
        style="danger",
    )
    def retire(self, t, d):
        revise(t, state="retired", withdrawal=d["evidence"])

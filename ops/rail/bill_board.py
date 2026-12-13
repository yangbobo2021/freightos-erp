# SPDX-FileCopyrightText: 2026 yangbobo2021
import json
from dataclasses import replace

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
from ..boards.forms import Lookup, area, choice, code, day, lines, number, proof, ref, text
from ..boards.freight import canonical_digest, ensure, money
from ..money import formatted
from . import common as c
from . import price_board as rates
from . import (
    pricing,
    stays,
)
from . import settlement as workflow
from . import statement as s
from .models import RailBill, RailStay, RailTariff

TARIFF = Lookup(
    RailTariff,
    ("number", "agreement", "party__name", "station__code"),
    lambda t: " · ".join([t.number, t.direction, t.agreement, t.party.name, t.currency]),
    lambda q, req, r: q.filter(state="active").select_related("party"),
)
STAY = ref(
    "stay",
    "在站记录|Stay",
    Lookup(
        RailStay,
        ("number", "wagon__serial", "box__code", "reference", "station__code"),
        rates.stay_name,
        lambda q, req, r: q.filter(state="closed").select_related("station"),
    ),
)
EXTRAS = [
    STAY,
    code("code", "合同服务代码|Service code", 24),
    number("quantity", "服务量|Quantity", hi="999999999.999"),
    code("issuer", "出具方|Issuer", 100),
    code("reference", "凭据号|Reference", 100),
    code("line", "凭据行|Line", 24, default="1"),
    proof(),
]
SCOPE = [
    ref("tariff", "站点费率|Tariff", TARIFF),
    day("start", "当地交还日起|Release date from"),
    day("end", "当地交还日止|Release date through"),
    choice("profile", "资料范围|Profile", s.PROFILES, default="contract"),
    money("stated", "对方账面总额|Counterparty total", 0, required=False),
    lines(
        "items",
        "指定设备记录，留空按账期|Optional selected stays",
        [STAY],
        lo=0,
        hi=200,
        default=[],
    ),
    lines("extras", "杂费凭据|Additional services", EXTRAS, lo=0, hi=200, default=[]),
]
SIGN = [
    *[replace(x, readonly=True) for x in SCOPE],
    text("snapshot", "计算依据|Snapshot", 64, readonly=True),
    text("authority", "通知、适用范围和责任依据|Notice, applicability and responsibility", 200),
    area("explanation", "偏差及代付复核说明|Variance and payer review", 300),
    proof("账单依据|Billing evidence"),
]
HELP = "账期以本站交还日为准。共用免费量时需一起核算当期所有适用设备。逐车核对通知、责任和授权后开账。|Use local release dates. Include the entire cycle for pooled allowances. Verify notice and liability per car."


def summary(data):
    t = data["tariff"]
    return group(
        "结算依据|Terms",
        [
            ("合同|Contract", t["agreement"]),
            ("站点 / 时区|Station / zone", t["station"] + " · " + t["zone"]),
            ("作业|Operation", label(stays.PURPOSES[t["purpose"]])),
            ("费用|Service", label(pricing.SERVICES[t["service"]])),
            ("方向|Side", label(pricing.DIRECTION[t["direction"]])),
            ("账期|Period", data["start"] + " — " + data["end"]),
            ("往来方|Party", t["party"]),
            ("设备次数|Visits", len(data["items"])),
            ("资料范围|Scope", label(s.PROFILES[data["profile"]])),
            ("分摊依据|Allocation", label(pricing.SHARES[t["allocation"]])),
            ("应计|Calculated", data["total"] + " " + data["currency"]),
            ("对方金额|Stated", data["stated"]),
            (
                "日历与版本|Calendar version",
                t["calendar"] + " · " + str(t["calendar_revision"]) if t["calendar"] else "",
            ),
        ],
    )


def details(data):
    return [
        summary(data),
        table(
            "逐车箱计费|Equipment charges",
            [
                "在站|Stay",
                "设备|Equipment",
                "交还凭证|Receipt",
                "计时起点|From",
                "交还|Released",
                "免费用量|Free",
                "余量|Unused",
                "转出|Lent",
                "超期|Debits",
                "转入|Credits",
                "净计|Net",
                "限额后|Dwell",
                "杂费|Extras",
                "合计|Total",
            ],
            [
                [
                    row["number"],
                    row["events"]["device"],
                    row["events"]["release"],
                    stamp(row["clock"]["start"]),
                    stamp(row["clock"]["end"]),
                    row["clock"]["free_used"],
                    row["carry"],
                    row["used"],
                    row["clock"]["debits"],
                    row["clock"]["credits"],
                    row["clock"]["units"],
                    row["clock"]["total"],
                    row["extras"],
                    row["amount"],
                ]
                for row in data["items"]
            ],
        ),
        table(
            "异常核对|Checks",
            ["在站|Stay", "原因|Reason", "实际分钟|Minutes", "可比样本|Prior stays", "P80"],
            [
                [
                    row["number"],
                    label(s.REASONS[code]),
                    row["minutes"],
                    row["history"]["count"],
                    row["history"].get("p80"),
                ]
                for row in data["items"]
                for code in row["flags"]
            ],
        ),
        table(
            "免费量抵扣|Transferred allowances",
            ["转出|From", "转入|To", "单位数|Units"],
            [[v["source"], v["to"], v["units"]] for v in data["transfers"]],
        ),
        table(
            "服务凭据|Vouchers",
            [
                "设备|Equipment",
                "服务|Code",
                "数量|Qty",
                "单位|Unit",
                "单价|Price",
                "金额|Amount",
                "出具方|Issuer",
                "凭据|Reference",
                "行|Line",
                "依据|Evidence",
            ],
            [
                [
                    next(i["events"]["device"] for i in data["items"] if i["id"] == x["stay"]),
                    x["code"],
                    x["quantity"],
                    x["unit"],
                    x["rate"],
                    x["amount"],
                    x["issuer"],
                    x["reference"],
                    x["line"],
                    x["evidence"],
                ]
                for x in data["extras"]
            ],
        ),
        table(
            "分摊核对|Allocation",
            ["设备|Equipment", "核算对象|Account", "单票|Shipment", "权重|Weight", "金额|Amount"],
            [
                [row["events"]["device"], v["number"], v["job"], v["basis"], v["amount"]]
                for row in data["items"]
                for v in row["splits"]
            ],
        ),
        table(
            "往来明细|Posting totals",
            ["核算对象|Account", "单票|Shipment", "金额|Amount"],
            [[x["number"], x["job"], x["amount"]] for x in data["shares"]],
        ),
    ]


def compare(d):
    data = s.calculate(d)
    values = dict(
        tariff=d["tariff"].pk,
        start=data["start"],
        end=data["end"],
        profile=data["profile"],
        stated=data["stated"],
        items=[dict(stay=x["id"]) for x in data["items"]],
        extras=[{f.key: x[f.key] for f in EXTRAS} for x in data["extras"]],
        snapshot=canonical_digest(data),
    )
    return suggestions(
        "new",
        [
            option(
                data["currency"] + " " + data["total"],
                "按交还先后核对免费余额，再分档计费。|Transfer credits in release order before tier pricing.",
                values,
                details(data),
            )
        ],
        HELP,
        [note(s.REASONS[key], "warn") for key in data["warnings"]],
    )


def posted(r):
    return table(
        "开账与核销|Postings",
        ["分录|Entry", "单票|Shipment", "金额|Value", "账单|Invoice", "状态|State"],
        [
            [
                external(x.charge, "charges"),
                external(x.charge.shipment, "shipments") if x.charge.shipment_id else "",
                formatted(x.charge.amount, r.currency),
                x.charge.invoice,
                label(
                    {
                        "invoiced": "已开账|Invoiced",
                        "paid": "已核销|Paid",
                        "void": "已撤销|Voided",
                    }.get(x.charge.state, "待核对|Check")
                ),
            ]
            for x in r.postings.select_related("charge__shipment").order_by("pk")
        ],
    )


def objections(r):
    return table(
        "异议与解决|Disputes",
        [
            "凭据号|Ref",
            "依据|Reason",
            "申请人|Raised by",
            "复核人|Reviewer",
            "决定|Decision",
            "结论|Evidence",
        ],
        [
            [
                x.reference,
                x.evidence,
                x.author.user.username,
                x.reviewer.user.username if x.reviewer_id else "",
                label(workflow.RESOLUTIONS.get(x.state, "处理中|Open")),
                x.decision,
            ]
            for x in r.disputes.select_related("author__user", "reviewer__user").order_by("-pk")
        ],
    )


@register
class Settlements(c.RailBoard):
    model = RailBill
    read = rates.READ
    write = FINANCE
    slug = s.SLUG
    title = "铁路站点结算|Rail station settlements"
    subtitle = "从设备交还核实账期、抵扣、杂费、委托分摊和异议。|Reconcile billing periods, service lines, credits and disputes."
    noun = "账单|Settlement"
    states = s.STATES
    select = (
        "tariff__station",
        "tariff__operator",
        "tariff__party",
        "tariff__calendar",
        "party",
        "issued_by__user",
        *rates.CHECK,
    )
    search = (
        "number",
        "tariff__number",
        "party__name",
        "tariff__agreement",
        "invoice",
        "vouchers__reference",
        "items__stay__number",
        "items__stay__wagon__serial",
        "items__stay__box__code",
    )
    filters = {
        "shipment": "items__stay__shares__order__shipment_id",
        "customer": ("party_id", "items__stay__shares__order__shipment__customer_id"),
        "container": "items__stay__box_id",
        "stay": "items__stay_id",
        "tariff": "tariff_id",
        "direction": "direction",
        "wagon": "items__stay__wagon_id",
    }
    columns = [
        "结算|Statement",
        "往来方|Party",
        "方向|Side",
        "账期截止|Period end",
        "金额|Amount",
        "币种|Currency",
        "账单|Invoice",
        "状态|Status",
    ]

    def row(self, r):
        return [
            link(r, self.slug),
            r.party.name,
            label(pricing.DIRECTION[r.direction]),
            r.end,
            formatted(r.amount, r.currency),
            r.currency,
            r.invoice,
            state(r.state, self.states),
        ]

    def display(self, r):
        data = r.facts
        return page(
            group(
                "责任与开账|Liability and posting",
                [
                    ("合同|Tariff", link(r.tariff, pricing.RATES)),
                    ("往来方|Party", external(r.party, "customers", "name")),
                    ("责任依据|Liability", r.authority),
                    ("异常复核|Exceptions", r.explanation),
                    ("账单号|Invoice", r.invoice),
                    ("开账时间|Posted", stamp(r.issued)),
                    ("经办人|Operator", r.issued_by.user.username if r.issued_by_id else ""),
                    ("到期日|Due", r.due),
                    ("开账依据|Evidence", r.posting),
                    ("SHA-256", r.snapshot),
                ],
            ),
            *details(data),
            posted(r),
            objections(r),
            c.decisions(r),
            table(
                "原始记录|Sources",
                ["记录|Stay", "设备|Unit", "送达凭证|Placement", "交还凭证|Release"],
                [
                    [
                        link(x.stay, stays.SLUG),
                        x.stay.facts["device"],
                        x.stay.reference,
                        row["events"]["release"],
                    ]
                    for x, row in zip(
                        r.items.select_related("stay").order_by("pk"), data["items"], strict=True
                    )
                ],
            ),
            extra=dict(
                state=r.state, total=data["total"], snapshot=r.snapshot, warnings=data["warnings"]
            ),
            notes=[note(s.REASONS[key], "warn") for key in data["warnings"]],
        )

    def downloads(self, r):
        return {"statement": ("逐车核对文件|Machine-readable details", r.number + "-rail.json")}

    def download(self, r, key):
        ensure(canonical_digest(r.facts) == r.snapshot, "原结算明细摘要不符。")
        return json.dumps(
            dict(
                number=r.number,
                state=r.state,
                invoice=r.invoice,
                due=str(r.due or ""),
                authority=r.authority,
                snapshot=r.snapshot,
                facts=r.facts,
            ),
            ensure_ascii=False,
            indent=2,
        ).encode(), "application/json"

    @command(
        "calculate",
        "核对铁路账期|Calculate rail charges",
        SCOPE,
        create=True,
        preview=True,
        style="ai",
        help=HELP,
    )
    def calculate(self, r, d):
        return compare(d)

    @command("new", "提交铁路结算|Submit settlement", SIGN, create=True)
    def new(self, r, d):
        return workflow.submit(self, d)

    @command(
        "review",
        "核准铁路结算|Review settlement",
        c.DECISION,
        roles=LEADS,
        when=c.pending,
        style="primary",
    )
    def review(self, r, d):
        workflow.review(self, r, d)

    @command(
        "issue",
        "登记铁路账单|Post invoice",
        [
            code("invoice", "账单号或核对号|Invoice or verification ID", 100),
            money("amount", "已核对金额|Verified total", 0),
            day("due", "到期日|Due"),
            proof(),
        ],
        when=lambda r: r.state == "approved",
        style="primary",
    )
    def post(self, r, d):
        workflow.post(self, r, d)

    @command(
        "cancel",
        "撤回未开结算|Withdraw",
        [proof()],
        when=lambda r: r.state in ("draft", "approved"),
        style="danger",
    )
    def cancel(self, r, d):
        workflow.withdraw(self, r, d)

    @command(
        "dispute",
        "提出铁路费用异议|Raise dispute",
        [code("reference", "异议编号|Reference", 100), proof()],
        when=lambda r: r.state == "issued",
    )
    def dispute(self, r, d):
        workflow.challenge(self, r, d)

    @command(
        "resolve",
        "处理铁路异议|Resolve dispute",
        [choice("decision", "处理结论|Resolution", workflow.RESOLUTIONS), proof()],
        roles=LEADS,
        when=lambda r: r.state == "disputed",
        style="primary",
    )
    def resolve(self, r, d):
        workflow.resolve(self, r, d)

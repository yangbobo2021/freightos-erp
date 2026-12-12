# SPDX-FileCopyrightText: 2026 yangbobo2021
import json
from decimal import Decimal
from statistics import median

from ..access import FINANCE, LEADS, revise
from ..boards.base import (
    Board,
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
from ..boards.forms import Lookup, choice, code, count, day, lines, number, proof, ref, text
from ..boards.freight import currency, ensure, money, qty
from ..controls.registers import CODES, REVIEW
from ..models import Role
from ..money import formatted
from ..supply.catalog import PRODUCTS
from . import common as c
from . import rent
from . import rent_service as service
from .models import StorageBill, StorageTariff

READ = (*FINANCE, Role.AUDITOR, Role.PRICING)
STATES = {
    "draft": "待复核|Review",
    "approved": "待登记|Ready",
    "rejected": "退回|Rejected",
    "issued": "已登记|Issued",
    "disputed": "异议中|Disputed",
    "void": "已撤销|Cancelled",
}
DECISIONS = {"uphold": "维持|Uphold", "correct": "修正后复算|Recalculate"}
PERIOD = [day("start", "开始日|Start"), day("end", "截止日（含）|Through")]
REVIEW_FIELDS = [choice("decision", "决定|Decision", REVIEW), proof()]
SCOPE = [
    ref(
        "tariff",
        "仓储价表|Rates",
        Lookup(
            StorageTariff,
            ("number", "reference", "contract__owner__name", "contract__warehouse__code"),
            lambda x: (
                f"{x.reference} · {x.contract.owner.name} · {x.contract.warehouse.code} · {x.currency}"
            ),
            lambda q, req, r: q.filter(state="active").select_related(
                "contract__owner", "contract__warehouse"
            ),
        ),
    ),
    *PERIOD,
]
SIGN = [text("snapshot", "底稿版本|Snapshot", 64, readonly=True), proof()]
RULE = [
    code("code", "费项代码|Fee code", 40),
    choice("service", "服务|Service", rent.SERVICES),
    choice("basis", "计量方式|Measure", rent.UNITS),
    ref("product", "限定商品|Limit to product", PRODUCTS, False),
    count("free_days", "每批免租日|Free days per lot", 0, 3650, default=0),
    qty("allowance", "每日免费量|Free units per day", 0, default="0"),
    number("step", "每档单位数|Units per increment", "0.000001", places=6, default="1"),
    number("rate", "每档单价|Rate per increment", 0, places=6),
    count("threshold", "首段档数|First tier increments", 1, 100000000, required=False),
    number("excess", "超出部分单价|Excess rate", 0, places=6, required=False),
    money("floor", "发生时最低收费|Minimum when used", 0, default="0"),
]


def rates_table(data):
    return table(
        "逐日计价规则|Rate rules",
        [
            "代码|Code",
            "项目|Service",
            "计量|Basis",
            "商品|SKU",
            "免租日|Free days",
            "免费量|Allowance",
            "步长|Increment",
            "单价|Rate",
            "首段|Tier",
            "超出|Excess",
            "最低|Floor",
        ],
        [
            [
                x["code"],
                label(rent.SERVICES[x["service"]]),
                label(rent.UNITS[x["basis"]]),
                x["product"],
                x["free_days"],
                x["allowance"],
                x["step"],
                x["rate"],
                x["threshold"],
                x["excess"],
                x["floor"],
            ]
            for x in data
        ],
    )


def approval(r):
    return group(
        "复核记录|Review record",
        [
            ("编制人|Prepared", r.author.user.username),
            ("编制依据|Evidence", r.evidence),
            ("复核人|Reviewed", r.reviewer.user.username if r.reviewer else ""),
            ("意见|Decision", r.decision),
            ("撤销|Withdrawal", r.reason),
        ],
    )


def bill_label(r):
    return link(r, rent.BILLS, hint=r.invoice)


def bill_history(q):
    return table(
        "对账与补差|Statements and adjustments",
        [
            "单号|Number",
            "起始|From",
            "截至|Through",
            "币种|Currency",
            "复算总额|Total",
            "应收或退费|Delta",
            "状态|Status",
        ],
        [
            [
                bill_label(x),
                x.start,
                x.end,
                x.currency,
                formatted(x.total, x.currency),
                formatted(x.amount, x.currency),
                state(x.state, STATES),
            ]
            for x in q.order_by("-pk")[:60]
        ],
    )


@register
class Tariffs(Board):
    module = "finance"
    slug = rent.RATES
    model = StorageTariff
    noun = "仓储价表|Warehouse rates"
    title = "仓储计费协议|Warehouse pricing"
    subtitle = (
        "配置免租期、日占用与各项服务的计价规则。|Set free time, occupancy and service rates."
    )
    read = READ
    write = (*FINANCE, Role.PRICING)
    states = CODES
    select = ("contract__owner", "contract__warehouse", "reviewer__user", "author__user")
    search = (
        "number",
        "contract__owner__name",
        "contract__warehouse__code",
        "contract__reference",
        "reference",
    )
    filters = {"customer": "contract__owner_id", "warehouse": "contract__warehouse_id"}
    columns = [
        "价表|Tariff",
        "货主|Owner",
        "仓库|Warehouse",
        "开始|From",
        "截止|Through",
        "币种|Currency",
        "每期最低|Minimum",
        "状态|Status",
    ]

    def row(self, r):
        return [
            link(r, self.slug, hint=r.reference),
            r.contract.owner.name,
            r.contract.warehouse.code,
            r.start,
            r.end,
            r.currency,
            formatted(r.minimum, r.currency),
            state(r.state, self.states),
        ]

    def display(self, r):
        return page(
            group(
                "协议|Agreement",
                [
                    ("合同|Contract", r.contract.reference),
                    ("货主|Owner", c.owner(r.contract)),
                    ("仓库|Warehouse", r.contract.warehouse.code),
                    ("价表号|Price reference", r.reference),
                    ("有效期|Validity", f"{r.start} — {r.end}"),
                    ("时区|Zone", r.contract.warehouse.zone),
                    ("币种|Currency", r.currency),
                    ("每期最低|Statement minimum", formatted(r.minimum, r.currency)),
                ],
            ),
            rates_table(
                [rent.rate_facts(x) for x in r.items.select_related("product").order_by("pk")]
            ),
            approval(r),
            bill_history(r.bills),
            extra=dict(state=r.state),
        )

    @command(
        "new",
        "新建仓储价表|New tariff",
        [
            ref("contract", "仓储协议|Contract", c.CONTRACTS),
            code("reference", "价表号|Reference", 100),
            *PERIOD,
            currency(),
            money("minimum", "每期最低金额|Minimum per statement", 0, default="0"),
            lines("items", "费项|Fees", RULE, hi=50),
            proof(),
        ],
        create=True,
        style="primary",
        help="除固定费外，各项按当地日单独计价。步长进位，超出首段的档数按超出单价。|Except fixed charges, each fee is measured daily. Round up increments, then apply excess pricing.",
    )
    def new(self, r, d):
        return service.submit(self, d)

    @command(
        "review",
        "复核启用|Review",
        REVIEW_FIELDS,
        roles=LEADS,
        when=lambda r: r.state == "draft",
        style="primary",
    )
    def review(self, r, d):
        service.activate(self, r, d)

    @command("withdraw", "停用|Retire", [proof()], roles=LEADS, when=lambda r: r.state == "active")
    def retire(self, r, d):
        ensure(not r.bills.filter(state__in=service.DRAFT).exists(), "请先核实待开账单。")
        revise(r, state="withdrawn", reason=d["evidence"])


def totals(facts, delta):
    currency = facts["currency"]
    return group(
        "费用汇总|Totals",
        [
            ("货主|Owner", facts["owner"]),
            ("仓库|Warehouse", facts["warehouse"]),
            ("期间|Period", facts["start"] + " — " + facts["end"]),
            ("时区|Zone", facts["zone"]),
            ("币种|Currency", currency),
            ("复算总额|Calculated total", facts["total"]),
            ("最低补足|Minimum top-up", facts["top_up"]),
            ("本次应收或退费|Net amount", formatted(delta, currency)),
        ],
    )


def per_code(facts):
    return table(
        "费项小计|Fees",
        ["代码|Code", "服务|Service", "计量|Basis", "金额|Amount"],
        [
            [
                x["code"],
                label(rent.SERVICES[x["service"]]),
                label(rent.UNITS[x["basis"]]),
                facts["subtotal"].get(x["code"], "0"),
            ]
            for x in facts["rates"]
        ],
    )


def daily(facts):
    return table(
        "逐日明细（前 150 行）|Daily breakdown (first 150)",
        [
            "日期|Day",
            "费项|Code",
            "实绩|Measured",
            "计价档数|Increments",
            "峰值依据|Peak source",
            "金额|Amount",
        ],
        [
            [x[k] for k in ("day", "code", "measure", "steps", "peak_at", "amount")]
            for x in facts["lines"][:150]
        ],
    )


def comparison(card, start, end, total):
    past = (
        card.bills.filter(current=True, end__lt=start)
        .order_by("-end")
        .values_list("total", "start", "end")[:12]
    )
    series = [x / ((e - s).days + 1) for x, s, e in past]
    if len(series) < 3:
        return []
    middle = median(series)
    mad = median(abs(x - middle) for x in series)
    current = total / ((end - start).days + 1)
    if abs(current - middle) > max(3 * mad, middle * Decimal("0.25")):
        base = formatted(middle, card.currency)
        amount = formatted(current, card.currency)
        return [
            note(
                f"日均 {amount} 与前 {len(series)} 期日均中位数 {base} 差异较大，请核对实绩与最低收费。|Daily average {amount} differs from the prior {len(series)} periods' median of {base}. Check activity and minimums.",
                "warning",
            )
        ]
    return []


def preview(card, start, end, prior=None):
    total, snapshot, data, delta = service.calculate(card, start, end, prior)
    numbers = dict(snapshot=snapshot)
    if not prior:
        numbers.update(tariff=card.pk, start=str(start), end=str(end))
    amt = card.currency + " " + formatted(delta, card.currency)
    count = len(data["events"])
    return suggestions(
        "adjust" if prior else "new",
        [
            option(
                amt,
                f"{card.contract.warehouse.zone} · {count} 笔实物流水。按日进位及原币舍入。|{card.contract.warehouse.zone} · {count} events. Daily increments and currency rounding.",
                numbers,
                [totals(data, delta), per_code(data), daily(data)],
            )
        ],
        notes=comparison(card, start, end, total),
    )


def dispute_log(r):
    return table(
        "异议核对|Disputes",
        ["编号|Reference", "事实|Evidence", "结论|Outcome", "依据|Review"],
        [
            [x.reference, x.evidence, label(DECISIONS.get(x.state, "核实中|Open")), x.decision]
            for x in r.disputes.order_by("pk")
        ],
    )


def posted(r):
    return r.current and r.state == "issued"


@register
class Bills(Board):
    module = "finance"
    slug = rent.BILLS
    model = StorageBill
    title = "仓储对账|Warehouse billing"
    subtitle = "逐日回放协议下的存量与作业，核准账单和调整。|Review daily usage and reconcile invoices and adjustments."
    noun = "对账单|Statement"
    read = READ
    write = FINANCE
    states = STATES
    columns = [
        "单据|Bill",
        "货主|Owner",
        "仓库|Site",
        "起始|Start",
        "截至|Through",
        "币种|Currency",
        "本次金额|This bill",
        "状态|State",
    ]
    select = (
        "tariff__contract__owner",
        "tariff__contract__warehouse",
        "author__user",
        "reviewer__user",
        "previous",
        "charge",
        "issued_by__user",
    )
    search = (
        "number",
        "tariff__contract__owner__name",
        "tariff__contract__warehouse__code",
        "tariff__reference",
        "invoice",
        "charge__number",
    )
    filters = {
        "customer": "tariff__contract__owner_id",
        "warehouse": "tariff__contract__warehouse_id",
    }

    def results(self):
        return super().results().defer("facts")

    def row(self, r):
        cn = r.tariff.contract
        return [
            bill_label(r),
            cn.owner.name,
            cn.warehouse.code,
            r.start,
            r.end,
            r.currency,
            formatted(r.amount, r.currency),
            label("需复算|Recheck", "held") if r.recheck else state(r.state, self.states),
        ]

    def display(self, r):
        facts = r.facts
        summary = totals(facts, r.amount)
        fees = per_code(facts)
        invoice = group(
            "账单|Invoice",
            [
                ("价表|Tariff", link(r.tariff, rent.RATES)),
                ("上一单|Prior statement", bill_label(r.previous) if r.previous else ""),
                ("本次登记号|Reference", r.invoice),
                ("到期|Due", r.due),
                ("费用|Charge", external(r.charge, "charges") if r.charge else ""),
                ("登记人|Posted by", r.issued_by.user.username if r.issued_by else ""),
                ("登记时间|Posted", stamp(r.issued)),
                ("依据|Evidence", r.posting),
            ],
        )
        notes = []
        if r.recheck:
            notes.append(
                note(
                    "有补录或异议，需要复算后核对差额。|Late postings or a dispute require recalculation.",
                    "warning",
                )
            )
        if r.state == "disputed":
            notes.append(note("异议未解决，暂停收付核销。|Disputed. Settlement paused.", "warning"))
        return page(
            summary,
            invoice,
            fees,
            daily(facts),
            table(
                "实绩来源（前 100 笔）|Movements (first 100)",
                ["日期|Date", "流水|Event", "作业|Type", "单号|Reference", "撤回|Reversed"],
                [
                    [
                        x["day"],
                        x["number"],
                        label(c.KINDS[x["kind"]]),
                        x["reference"],
                        label("已撤|Reversed") if x["cancelled"] else "",
                    ]
                    for x in facts["events"][:100]
                ],
            ),
            rates_table(facts["rates"]),
            approval(r),
            dispute_log(r),
            bill_history(r.adjustments) if r.adjustments.exists() else None,
            notes=notes,
            extra=dict(
                state=r.state,
                total=facts["total"],
                amount=formatted(r.amount, r.currency),
                subtotal=facts["subtotal"],
                charge=r.charge_id,
                recheck=r.recheck,
                current=r.current,
            ),
            prints=[
                dict(
                    title=["仓储费用对账单", "Warehouse statement"],
                    code=r.invoice,
                    sections=[summary, invoice, fees],
                    footer=["以正式开票记录为准", "Reconcile against the issued invoice"],
                )
            ]
            if r.issued
            else [],
        )

    def downloads(self, r):
        return {
            "detail": ("计费底稿与逐笔流水|Pricing and event evidence", r.number + "-billing.json")
        }

    def download(self, r, key):
        return json.dumps(
            dict(
                number=r.number,
                snapshot=r.snapshot,
                previous=r.previous.number if r.previous_id else None,
                facts=r.facts,
            ),
            ensure_ascii=False,
            indent=2,
        ).encode(), "application/json"

    @command(
        "calculate", "计算仓储费用|Calculate fees", SCOPE, create=True, preview=True, style="ai"
    )
    def calculate(self, r, d):
        return preview(d["tariff"], d["start"], d["end"])

    @command("new", "提交对账单|Submit statement", [*SCOPE, *SIGN], create=True)
    def new(self, r, d):
        return service.prepare(self, d)

    @command("reprice", "复算差额|Recalculate", when=posted, preview=True, style="ai")
    def reprice(self, r, d):
        return preview(r.tariff, r.start, r.end, r)

    @command("adjust", "提交复算|Submit adjustment", SIGN, when=posted)
    def adjust(self, r, d):
        return service.prepare(self, d, r)

    @command(
        "review",
        "复核对账|Review statement",
        REVIEW_FIELDS,
        when=lambda r: r.state == "draft",
        roles=LEADS,
        style="primary",
    )
    def review(self, r, d):
        service.review(self, r, d)

    @command(
        "issue",
        "登记账单|Post invoice",
        [
            code("invoice", "账单或补差编号|Invoice or adjustment reference", 100),
            day("due", "到期日|Due"),
            proof(),
        ],
        when=lambda r: r.state == "approved",
        style="primary",
    )
    def issue(self, r, d):
        service.issue(self, r, d)

    @command(
        "cancel",
        "撤销待开单|Void draft",
        [proof()],
        when=lambda r: r.state in service.DRAFT,
        roles=LEADS,
    )
    def cancel(self, r, d):
        service.cancel(self, r, d)

    @command(
        "dispute",
        "登记异议|Open dispute",
        [code("reference", "异议编号|Reference", 100), proof()],
        when=posted,
    )
    def dispute(self, r, d):
        service.dispute(self, r, d)

    @command(
        "resolve",
        "处理异议|Resolve dispute",
        [choice("decision", "处理|Decision", DECISIONS), proof()],
        roles=LEADS,
        when=lambda r: r.state == "disputed",
        style="primary",
    )
    def resolve(self, r, d):
        service.resolve(self, r, d)

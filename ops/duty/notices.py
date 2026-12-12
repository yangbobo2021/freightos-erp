# SPDX-FileCopyrightText: 2026 yangbobo2021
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
from ..boards.forms import Lookup, choice, code, count, day, flag, lines, proof, ref, text
from ..boards.freight import currency, money
from ..controls.registers import REVIEW
from ..models import Document, Role
from ..money import formatted
from ..tariff.books import CustomsBoard
from . import posting, reconcile
from .estimates import RUNS
from .models import DutyNotice, DutyRun
from .plans import PEOPLE

RUN = Lookup(
    DutyRun,
    ("number", "revision__entry__number", "revision__entry__shipment__number"),
    lambda r: (
        f"{r.number} · {r.revision.entry.number} · {r.currency} · {formatted(r.duty, r.currency)}"
    ),
    lambda q, req, r: q.filter(state="active").select_related("revision__entry"),
)
PAPER = Lookup(
    Document,
    ("number", "filename", "shipment__number"),
    lambda d: f"{d.shipment.number} · {d.number} · {d.filename}",
    lambda q, req, r: (
        q.filter(kind="other", reviewed_by__isnull=False, archived_reason="")
        .select_related("shipment")
        .defer("data")
    ),
)
SOURCE = [
    ref("run", "已核定估算|Reviewed valuation", RUN),
    ref("document", "已核实税单原件|Verified assessment document", PAPER),
]
DETAILS = [
    text("authority", "征收或代征机构|Collecting authority", 160),
    text("reference", "税单号|Assessment reference", 100),
    text("entry_ref", "申报回执号|Declaration reference", 120),
    day("issued", "开立日|Issued"),
    day("due", "应缴日|Due"),
    choice("method", "收付方式|Payment arrangement", reconcile.METHODS),
    text("account", "递延账户或支付依据|Deferment account or payment basis", 120, False),
    currency(),
    money("total", "税单合计|Total assessed", lo="0"),
    lines(
        "items",
        "税单逐项核对|Assessed lines",
        [
            count("item", "申报行|Item", hi=999999),
            code("tax", "税项|Tax code", 24),
            money("amount", "实际税额|Assessed amount", lo="0"),
            money("credit", "实际可回收额|Recoverable amount", lo="0"),
        ],
        hi=1500,
    ),
    text("variance", "差异说明及依据|Reconciliation evidence", 300, False),
    text("snapshot", "原件版本|Snapshot", 64, False, readonly=True),
    proof(),
]


def rows(n):
    return table(
        "核定差异|Estimate vs assessment",
        [
            "申报行|Item",
            "SKU",
            "税号|Code",
            "项目|Tax",
            "估算额|Estimate",
            "实际额|Assessed",
            "差额|Difference",
            "预计回收|Est. credit",
            "可回收|Credit",
        ],
        [
            [
                x["seq"],
                x["sku"],
                x["code"],
                r["key"],
                r["estimated"],
                r["amount"],
                r["delta"],
                r["estimated_credit"],
                r["credit"],
            ]
            for x in n.result["items"]
            for r in x["taxes"]
        ],
    )


def learned(n):
    return (
        table(
            "同货主已办理税单 · 历史偏差|Prior matched assessments · same owner",
            [
                "申报行|Item",
                "税项|Tax",
                "可比单据|Samples",
                "有差异|Variances",
                "历史差额中位数 %|Median change %",
                "提示|Flag",
                "近期依据|Recent cases",
            ],
            [
                [
                    x["seq"],
                    x["key"],
                    x["n"],
                    x["changed"],
                    x["median"],
                    label("偏离历史|Unusual", "warning") if x["shift"] else label("常规|Typical"),
                    ", ".join(x["examples"]),
                ]
                for x in n.comparison
            ],
        )
        if n.comparison
        else None
    )


@register
class Notices(CustomsBoard):
    slug = posting.NOTICES
    model = DutyNotice
    title = "税单与垫付|Assessments & advances"
    noun = "税单|Assessment"
    subtitle = "按申报行核实外部税额，区分直付、垫付、递延和争议处理。|Reconcile assessments, collect advances and manage disputes."
    states = reconcile.STATUS
    write = (*CustomsBoard.write, Role.FINANCE, Role.ACCOUNTANT)
    read = PEOPLE
    select = (
        "run__revision__entry__shipment",
        "document",
        "author__user",
        "reviewer__user",
        "posted_by__user",
        "recovery",
        "payable",
    )
    filters = {
        "shipment": "run__revision__entry__shipment_id",
        "customer": "run__revision__entry__shipment__customer_id",
        "entry": "run__revision__entry_id",
        "method": "method",
    }
    search = (
        "number",
        "run__number",
        "authority",
        "reference",
        "entry_ref",
        "run__revision__entry__number",
        "run__revision__entry__shipment__number",
    )
    columns = [
        "税单|Record",
        "申报|Entry",
        "外部税单号|Reference",
        "方式|Method",
        "到期|Due",
        "币种|Currency",
        "税额|Tax",
        "差异|Variance",
        "状态|State",
    ]

    def query(self):
        return super().query().defer("document__data", "document__text")

    def row(self, n):
        return [
            link(n, self.slug),
            n.run.revision.entry.number,
            n.reference,
            label(reconcile.METHODS[n.method]),
            str(n.due),
            n.currency,
            formatted(n.total, n.currency),
            formatted(n.difference, n.currency),
            label("争议|Disputed", "warning") if n.disputed else state(n.state, self.states),
        ]

    def display(self, n):
        paid, collected = posting.exposure(n)
        cc = n.currency
        j = posting.job(n)
        warns = []
        if n.disputed:
            warns.append(
                note(
                    [n.dispute + " · 相关账单暂停核销。", n.dispute + " · Settlement on hold."],
                    "warning",
                )
            )
        if n.document.version != n.file_version or n.document.archived_reason:
            warns.append(
                note(
                    "税单原件已有变更，请核对撤销和重录。|Source changed. Check withdrawal and replacement.",
                    "warning",
                )
            )
        financial = self.req.commercial and n.payable_id
        return page(
            group(
                "核验依据|Evidence",
                [
                    ("运输单票|Shipment", external(j, "shipments")),
                    ("估算|Estimate", link(n.run, RUNS)),
                    ("申报回执|Declaration", n.entry_ref),
                    ("税单原件|Original", external(n.document, "documents")),
                    ("机构|Authority", n.authority),
                    ("外部税单|Notice", n.reference),
                    ("开立|Issued", str(n.issued)),
                    ("期限|Due", str(n.due)),
                    ("方式|Method", label(reconcile.METHODS[n.method])),
                    ("账户依据|Account", n.account),
                    ("差异说明|Variance", n.variance),
                    ("核实依据|Evidence", n.evidence),
                    ("审核意见|Decision", n.decision),
                    ("支付安排|Payment", n.payer_proof),
                    ("办理时间|Processed", stamp(n.received_at)),
                    ("撤销|Void", n.reason),
                ],
            ),
            rows(n),
            learned(n),
            table(
                "复核后到岸成本|Revised landed cost",
                [
                    "行|Item",
                    "品名|Product",
                    "发票|Invoice",
                    "单位|Unit",
                    "预计成本|Estimated",
                    "实际含税|Outlay",
                    "可回收|Credit",
                    "调整后|Revised",
                    "单位成本|Unit cost",
                ],
                [
                    [
                        x["seq"],
                        x["description"],
                        x["invoice"],
                        x["unit"],
                        x["estimated"],
                        x["cash"],
                        x["credit"],
                        x["landed"],
                        x["landed_unit"],
                    ]
                    for x in n.result["items"]
                ],
            ),
            group(
                "代收代付|Disbursement",
                [
                    ("应付|Payable", external(n.payable, "charges")),
                    ("应收|Reimbursement", external(n.recovery, "charges")),
                    ("已付|Paid", formatted(paid, cc)),
                    ("已收|Collected", formatted(collected, cc)),
                    ("垫付净额|Net advanced", formatted(paid - collected, cc)),
                ],
            )
            if financial
            else None,
            table(
                "处理轨迹|Activity",
                ["时间|At", "操作|Action", "经办|User", "状态|State", "凭证|Evidence"],
                [
                    [
                        stamp(x.time),
                        label(reconcile.ACTIONS[x.kind]),
                        x.actor.user.username,
                        state(x.state, self.states),
                        x.evidence,
                    ]
                    for x in n.events.select_related("actor__user")
                ],
            ),
            notes=warns,
            metrics=[
                ("币种|Currency", cc),
                ("外部税额|Assessed", formatted(n.total, cc)),
                ("差额|Variance", formatted(n.difference, cc)),
                ("实际成本|Landed", n.result["totals"]["landed"]),
            ],
            extra=dict(
                state=n.state,
                disputed=n.disputed,
                totals=n.result["totals"],
                signals=n.comparison,
                **(
                    dict(
                        payable=n.payable_id,
                        recovery=n.recovery_id,
                        advance=formatted(paid - collected, cc),
                    )
                    if self.req.commercial
                    else {}
                ),
            ),
        )

    @command(
        "match",
        "对照税单|Compare notice",
        SOURCE,
        create=True,
        style="ai",
        preview=True,
        help="选择同票已核实的其他类单证。表头 item,tax,amount,credit 可提取实际明细，其他格式手工核对。|Use a verified Other document. For extraction use item,tax,amount,credit. Verify other formats manually.",
    )
    def match(self, r, d):
        values, parsed = reconcile.read(d["run"], d["document"])
        forecast = reconcile.forecast(d["run"].result)
        return suggestions(
            "new",
            [
                option(
                    "按原件对照估算|Verify against original"
                    if parsed
                    else "逐项核实税额|Enter actual amounts",
                    "已读取结构化明细，请核对金额。|Check extracted figures."
                    if parsed
                    else "仅列出原估算行，请从原件填写实际金额及可回收额。|Only estimated lines are listed. Enter actual and recoverable amounts from the document.",
                    values,
                    [
                        table(
                            "估算参考|Expected amounts",
                            ["行|Item", "税项|Tax", "预计|Estimated", "预计可回收|Est. credit"],
                            [
                                [k[0], k[1], x["amount"], x["recoverable"]]
                                for k, x in forecast.items()
                            ],
                        )
                    ],
                )
            ],
            "以税单和复核结果为准，估算金额不会带入实收额。|Estimated figures do not populate assessed amounts.",
        )

    @command("new", "登记税单|Record assessment", [*SOURCE, *DETAILS], create=True, style="primary")
    def new(self, r, d):
        return posting.create(self, d)

    @command(
        "review",
        "独立复核税单|Review assessment",
        [
            choice("decision", "决定|Decision", REVIEW),
            flag("changes", "已核实差额及偏差提示|Verified deviations and warnings"),
            proof(),
        ],
        roles=LEADS,
        when=lambda n: n.state == "draft",
        style="primary",
    )
    def review(self, n, d):
        posting.review(self, n, d)

    @command(
        "post",
        "办理收付|Process disbursement",
        [
            text("invoice", "追收单号|Reimbursement number", 100, False),
            day("recover_by", "追收期限|Collection due", False),
            proof("客户直付回执或代付及追收委托|Customer receipt or payment mandate"),
        ],
        roles=FINANCE,
        when=lambda n: n.state == "active" and not n.disputed,
        style="primary",
    )
    def post(self, n, d):
        posting.post(self, n, d)

    @command(
        "dispute",
        "登记异议|Dispute",
        [proof()],
        when=lambda n: n.state in ("active", "issued") and not n.disputed,
    )
    def dispute(self, n, d):
        posting.dispute(self, n, d, True)

    @command(
        "resolve",
        "确认原税单|Confirm original",
        [proof("外部处理结论|Authority decision")],
        roles=LEADS,
        when=lambda n: n.disputed,
    )
    def resolve(self, n, d):
        posting.dispute(self, n, d, False)

    @command(
        "void",
        "撤销税单|Void assessment",
        [proof("更正依据、收付冲回及外部撤销凭证|Correction, reversals and external cancellation")],
        roles=LEADS,
        when=lambda n: n.state in reconcile.OPEN,
        style="danger",
    )
    def void(self, n, d):
        posting.void(self, n, d)

# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db.models import Exists, OuterRef

from ..access import FINANCE, LEADS, Conflict, record_event, revise
from ..boards.base import (
    command,
    external,
    group,
    link,
    note,
    option,
    page,
    register,
    state,
    suggestions,
    table,
)
from ..boards.forms import Lookup, choice, day, lines, number, pair, proof, ref, text
from ..boards.freight import ensure
from ..ledger import received
from ..models import Charge, Customer, Role
from ..money import formatted
from ..records import ensure_open
from . import bills
from .common import HubBoard
from .models import HubAgreement, HubClearing, HubPlan, HubPosting, ProfitChange
from .sharing import STATUS, post, price, report_sections, reverse, settled, split
from .terms import REVIEW_FIELDS, verify

ENTRY = {
    "invoiced": "未结|Open",
    "paid": "已结清|Settled",
    "held": "有异议|Disputed",
    "adjusting": "冲销待复核|Reversal pending",
    "void": "已冲销|Reversed",
}
TERMS = Lookup(
    HubAgreement,
    ("number", "label", "origin", "destination", "client__name"),
    lambda t: f"{t.number} · {t.label} · {t.currency}",
    {"state": "active"},
)
TRANSIT = Lookup(
    HubPlan,
    ("number", "shipment__number", "shipment__customer_name"),
    lambda r: r.number + " · " + r.shipment.number + " · " + r.shipment.customer_name,
    lambda q, req, r: q.filter(state="done").select_related("shipment"),
)
INCOME = Lookup(
    Charge,
    ("number", "party", "invoice", "shipment__number"),
    lambda c: (
        f"{c.number} · {c.invoice} · {c.party} · {formatted(c.amount, c.currency)} {c.currency}"
    ),
    {"state__in": ["invoiced", "paid"], "direction": "AR", "pass_through": False},
)
AGENTS = Lookup(
    Customer,
    ("number", "name"),
    lambda r: r.number + " · " + r.name,
    lambda q, req, r: q.filter(hub_shares__terms=r.terms),
)
SOURCE = [
    ref("terms", "适用协议|Agreement", TERMS),
    ref("plan", "联运计划|Transfer plan", TRANSIT),
    ref("income", "沿用等额客户应收|Existing client receivable", INCOME, False),
]
CONFIRM = [
    text("reference", "结算批号|Settlement reference", 100),
    day("due", "到期日|Due date"),
    day(
        "bill_on",
        "分方制单日|Separate billing date",
        False,
        hint="填写后按批号为每个往来方出具独立账单。留空仅登记外部凭据。|Set to issue separate bills under this reference. Leave blank to record external documents only.",
    ),
    proof("结算凭据|Evidence"),
]
DIFF = lines(
    "targets",
    "调整后代理净利润|Revised net profits",
    [
        ref("agent", "代理|Agent", AGENTS),
        number("amount", "新利润|New profit", lo="-99999999999999.999", hi="99999999999999.999"),
    ],
    hint="空缺的代理保持不变。差额计入本公司。|Omitted partners stay unchanged. The company takes the balance.",
)
SNAP = text("snapshot", "测算版本|Calculation version", 64, readonly=True)


def waiting(r):
    return r.changes.filter(state="review").first()


def last(r):
    return r.changes.filter(state="issued").order_by("-id").first()


def adjustable(r):
    return r.state == "issued" and waiting(r) is None and not bills.pending(r)


@register
class Clearings(HubBoard):
    model = HubClearing
    slug = "hub-clearing"
    title = "代理分润|Hub clearing"
    noun = "结算|Clearing"
    subtitle = "核对每票服务费、各方净额和原有客户应收，按批准的差额调整。|Review fees, existing receivables and partner balances."
    read = (*FINANCE, Role.AUDITOR)
    write = FINANCE
    select = ("terms", "plan__shipment", "author__user", "reviewer__user", "income")
    states = STATUS
    columns = [
        "结算单|Statement",
        "单票|Shipment",
        "协议|Agreement",
        "货主|Client",
        "共同盈亏|Pool",
        "本公司初分净额|Initial retained",
        "状态|State",
    ]
    filters = {
        "shipment": "plan__shipment_id",
        "consol": "plan__shipment__consol_id",
        "customer": ("plan__shipment__customer_id", "terms__partners__agent_id"),
    }
    search = (
        "number",
        "reference",
        "plan__number",
        "plan__shipment__number",
        "plan__shipment__customer_name",
        "terms__label",
        "changes__reference",
        "postings__bill__number",
        "postings__charge__number",
        "terms__partners__agent__name",
    )

    def query(self):
        linked = HubPosting.objects.filter(clearing_id=OuterRef("pk"))
        return (
            super()
            .query()
            .annotate(
                reversing=Exists(linked.filter(bill__state="adjusting")),
                changing=Exists(
                    ProfitChange.objects.filter(clearing_id=OuterRef("pk"), state="review")
                ),
                disputed=Exists(linked.filter(bill__state="held")),
            )
        )

    def row(self, r):
        status = state(r.state, self.states)
        if r.reversing:
            status = state("adjusting", ENTRY)
        elif r.changing:
            status = state("review", {"review": "调整待复核|Change pending"})
        elif r.disputed:
            status = state("held", ENTRY)
        code = " " + r.report["code"]
        return [
            link(r, self.slug),
            external(r.plan.shipment, "shipments"),
            link(r.terms, "hub-terms", "label"),
            r.report["client"],
            r.report["margin"] + code,
            r.report["retained"] + code,
            status,
        ]

    def display(self, r):
        revisions = list(r.changes.select_related("author__user", "reviewer__user").order_by("id"))
        current = settled(r)
        heading = group(
            "原始凭据|Sources",
            [
                ("计划|Plan", link(r.plan, "hub-plans")),
                ("协议|Agreement", link(r.terms, "hub-terms")),
                ("单票|Shipment", external(r.plan.shipment, "shipments")),
                ("沿用应收|Prior revenue", external(r.income, "charges") if r.income else ""),
                ("分方制单日|Separate billing date", r.billing.get("on") or "—"),
                ("参考|Reference", r.reference),
                ("到期|Due", str(r.due)),
                ("制单|Author", r.author.user.username),
                ("依据|Evidence", r.evidence),
                ("复核|Reviewer", r.reviewer.user.username if r.reviewer else ""),
                ("核准依据|Review", r.decision),
                ("撤回|Void", r.void_reason),
            ],
        )
        charges = table(
            "新登记收付|New ledger entries",
            [
                "批号|Reference",
                "费用号|Charge",
                "分方账单|Bill",
                "方向|Side",
                "参与方|Party",
                "金额|Amount",
                "未结|Open",
                "状态|State",
            ],
            [
                [
                    p.charge.invoice,
                    external(p.charge, "charges"),
                    external(p.bill, "bills") if p.bill_id else "—",
                    p.charge.direction,
                    p.charge.party,
                    formatted(p.charge.amount, r.terms.currency),
                    formatted(
                        p.charge.amount - received(p.charge) if p.charge.state == "invoiced" else 0,
                        r.terms.currency,
                    ),
                    state(
                        p.bill.state if p.bill_id and p.bill.state != "issued" else p.charge.state,
                        ENTRY,
                    ),
                ]
                for p in r.postings.select_related("charge", "bill")
                .prefetch_related("charge__payments")
                .order_by("id")
            ],
        )
        history = table(
            "各次调整|Adjustments",
            [
                "版本|Change",
                "分方制单日|Separate billing date",
                "状态|State",
                "参考|Ref",
                "经办|Prepared",
                "原因|Reason",
                "复核|Reviewed",
                "凭证|Authority",
                "撤回|Void",
            ],
            [
                [
                    x.number,
                    x.billing.get("on") or "—",
                    state(x.state, STATUS),
                    x.reference,
                    x.author.user.username,
                    x.evidence,
                    x.reviewer.user.username if x.reviewer else "",
                    x.decision,
                    x.void_reason,
                ]
                for x in revisions
            ],
        )
        reports = [
            table(
                "调整明细 · " + x.number + "|Change · " + x.number,
                [
                    "参与方|Party",
                    "调整前|Before",
                    "差额|Change",
                    "新净利润|Profit",
                    "新结余|Balance",
                ],
                [
                    [s["name"], s["before"], s["change"], s["profit"], s["balance"]]
                    for s in x.report["shares"]
                ],
            )
            for x in reversed(revisions)
        ]
        sections = [heading, *report_sections(current), charges]
        pending_reversal = bills.pending(r)
        draft = waiting(r) or r
        proof = (
            bills.proof_table(r)
            if pending_reversal
            else bills.header_table(draft)
            if draft.state == "review" and draft.billing
            else None
        )
        return page(
            proof,
            *sections,
            history,
            *reports,
            notes=[
                note(
                    "调整待复核，批准后将只生成差额。|A pending adjustment only posts the difference when approved.",
                    "warning",
                )
            ]
            if draft != r
            else [
                note(
                    "整批冲销待复核，相关账单已暂停核销。请逐张核对冲销依据。|Batch reversal pending. Payments on those bills are suspended. Check each proposed credit.",
                    "warning",
                )
            ]
            if pending_reversal
            else [],
            prints=[
                {
                    "title": pair("内部核对件 · 含全部参与方|Internal allocation · all parties"),
                    "code": r.number,
                    "sections": sections,
                    "footer": pair(STATUS[r.state]),
                }
            ],
            extra={
                "state": r.state,
                "billing": r.billing,
                "pending_reversal": pending_reversal,
                "original": r.report,
                "current": current,
                "changes": [
                    {"number": x.number, "state": x.state, "report": x.report, "billing": x.billing}
                    for x in revisions
                ],
            },
        )

    @command("price", "测算分润|Price transfer", SOURCE, create=True, preview=True, style="ai")
    def calculate(self, r, d):
        report, key = price(**d)
        vals = {k: v.pk if v else None for k, v in d.items()}
        vals["snapshot"] = key
        return suggestions(
            "new",
            [
                option(
                    d["plan"].number + " · " + d["terms"].number,
                    "核对各方费用归属、协议比例及本公司留存。|Reconcile charges, profit weights and retained balance.",
                    vals,
                    report_sections(report),
                )
            ],
            "按实际启运日选用协议，正负净额分别转应付或应收。|Terms use the departure date. Signed balances become payables or receivables.",
        )

    @command(
        "new", "提交分润|Submit settlement", [*SOURCE, SNAP, *CONFIRM], create=True, style="hidden"
    )
    def new(self, r, d):
        report, key = price(d["terms"], d["plan"], d["income"])
        if key != d["snapshot"]:
            raise Conflict("请根据当前依据重新测算。")
        billing = bills.basis(
            self.req,
            d["plan"].shipment,
            report,
            d["reference"],
            d.pop("bill_on"),
            d["due"],
            income=d["income"],
        )
        return self.add(
            HubClearing, "HC", author=self.req.member, report=report, billing=billing, **d
        )

    @command(
        "review",
        "复核分润|Review settlement",
        REVIEW_FIELDS,
        when=lambda r: r.state == "review",
        roles=LEADS,
        style="primary",
    )
    def review(self, r, d):
        verify(self, r.author_id)
        r.reviewer = self.req.member
        r.decision = d["evidence"]
        if d["decision"] == "approve":
            post(self, r)
        else:
            revise(r, state="rejected")

    @command("preview", "调整分润|Revise profits", [DIFF], preview=True, when=adjustable)
    def preview(self, r, d):
        ensure_open(r.plan.shipment)
        report = split(settled(r), d["targets"], r.terms.currency)
        values = {
            "targets": [{"agent": x["agent"].pk, "amount": str(x["amount"])} for x in d["targets"]]
        }
        return suggestions(
            "adjust",
            [
                option(
                    r.number,
                    "核对每位代理的差额。|Verify each difference.",
                    values,
                    report_sections(report),
                )
            ],
            "历史单据与已核销金额均保留。|The original ledger and receipts remain on file.",
        )

    @command(
        "adjust", "提交差额|Submit adjustment", [DIFF, *CONFIRM], when=adjustable, style="hidden"
    )
    def adjust(self, r, d):
        ensure_open(r.plan.shipment)
        report = split(settled(r), d.pop("targets"), r.terms.currency)
        ensure(
            d["reference"] != r.reference
            and not r.changes.filter(reference=d["reference"]).exists(),
            "请使用新的调整批号。",
        )
        billing = bills.basis(
            self.req,
            r.plan.shipment,
            report,
            d["reference"],
            d.pop("bill_on"),
            d["due"],
            change=True,
        )
        change = self.add(
            ProfitChange,
            "HX",
            clearing=r,
            author=self.req.member,
            report=report,
            billing=billing,
            **d,
        )
        record_event(self.req, change, "proposed", r.number, reference=change.reference)

    @command(
        "decide",
        "复核差额|Review adjustment",
        REVIEW_FIELDS,
        roles=LEADS,
        when=lambda r: r.state == "issued" and waiting(r) is not None,
    )
    def decide(self, r, d):
        change = waiting(r)
        verify(self, change.author_id)
        change.reviewer = self.req.member
        change.decision = d["evidence"]
        if d["decision"] == "approve":
            post(self, r, change)
        else:
            revise(change, state="rejected")
            record_event(self.req, change, "rejected", r.number, evidence=d["evidence"])

    @command(
        "reverse",
        "撤回最近调整|Reverse latest adjustment",
        [proof()],
        roles=LEADS,
        help="有分方账单时会整批提交冲销复核。仅外部登记时直接撤回。|Separate bills require approval of the full batch reversal. External entries reverse immediately.",
        when=lambda r: adjustable(r) and last(r) is not None,
    )
    def reverse(self, r, d):
        reverse(self, r, last(r), d["evidence"])

    @command(
        "void",
        "撤回结算|Reverse settlement",
        [proof()],
        roles=LEADS,
        help="有分方账单时会整批提交冲销复核。仅外部登记时直接撤回。|Separate bills require approval of the full batch reversal. External entries reverse immediately.",
        when=lambda r: adjustable(r) and last(r) is None,
    )
    def void(self, r, d):
        reverse(self, r, None, d["evidence"])

    @command(
        "resolve",
        "处理整批冲销|Review batch reversal",
        [
            choice(
                "decision",
                "决定|Decision",
                {
                    "approve": "同意冲销|Approve",
                    "reject": "退回|Reject",
                    "withdraw": "撤回我的申请|Withdraw my request",
                },
            ),
            proof("处理依据|Review evidence"),
        ],
        roles=LEADS,
        style="primary",
        when=bills.pending,
    )
    def resolve(self, r, d):
        bills.resolve(self, r, last(r), d["decision"], d["evidence"])

# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal

from django.utils import timezone
from rest_framework.renderers import JSONRenderer

from ..access import FINANCE, LEADS, Conflict, record_event, revise
from ..boards.base import (
    Board,
    command,
    external,
    label,
    link,
    option,
    register,
    state,
    suggestions,
)
from ..boards.forms import Lookup, choice, code, day, lines, number, proof, ref, text
from ..boards.freight import PARTIES, currency, digest, ensure, money
from ..liner.models import OCCUPIED, PortCall, SpaceRequest, VisitService, Voyage
from ..models import Charge, Role
from ..money import formatted, require_amount
from . import learn, ledger
from .ledger import ACCOUNTING, ACCOUNTS, SIDES, STATES, TYPES, actual, budget, revision
from .models import AgencyAccount, AgencyReview
from .reports import amounts, bills, render, warn_delta

READ = (*FINANCE, Role.AUDITOR)
FLEET = Lookup(
    Voyage,
    ("number", "voyage", "vessel", "line"),
    lambda x: f"{x.number} · {x.vessel} / {x.voyage}",
    lambda q, r, a: q.exclude(state__in=("draft", "cancelled")),
)
PORTS = Lookup(
    PortCall,
    ("number", "voyage__voyage", "port", "terminal"),
    lambda c: f"{c.number} · {c.port} · {c.voyage.voyage}",
    lambda q, r, a: q.exclude(voyage__state__in=("draft", "cancelled")).select_related("voyage"),
)
LOTS = Lookup(
    SpaceRequest,
    ("number", "reference", "bill", "goods"),
    lambda x: f"{x.number} · {x.bill} · {x.reference}",
    lambda q, r, a: q.filter(
        voyage_id=a.voyage_id, principal=a.principal, state__in=OCCUPIED
    ).exclude(bill=""),
)
SERVICE = Lookup(
    VisitService,
    ("reference", "name", "vendor__name"),
    lambda x: f"{x.reference} · {x.name}",
    lambda q, r, a: q.filter(call__voyage_id=a.voyage_id, state="finished"),
)
CHARGES = Lookup(
    Charge,
    ("number", "shipment__number", "party", "invoice"),
    lambda c: f"{c.number} · {c.party} · {formatted(c.amount, c.currency)} {c.currency}",
    lambda q, r, a: (
        q.filter(
            state="paid",
            shipment__sea_parts__booking__allocations__voyage_id=a.voyage_id,
            shipment__sea_parts__active=True,
        )
        .exclude(agency_movements__voided="")
        .distinct()
        if a.voyage_id
        else q.none()
    ),
)
FX = [
    currency("currency", "凭单原币|Original currency"),
    money("original", "原币金额|Original amount"),
    number(
        "fx",
        "每原币单位折合结算币|Settlement units per source unit",
        "0.00000001",
        "9999999999.99999999",
        8,
        default="1",
    ),
    text("source", "汇率来源与日期|FX source and date", 240, False),
]
BUDGET = [
    lines(
        "rows",
        "预估收支|Estimated flows",
        [
            code("key", "行号|Code", 40),
            choice("side", "类型|Type", ACCOUNTING),
            text("label", "项目|Item", 140),
            *FX,
        ],
    ),
    money("requested", "申请预拨金额（结算币）|Funding request", lo=0, default=0),
    proof("预算或修订依据|Budget evidence"),
]


def before(a):
    return a.state == "draft"


def reviewing(a):
    return a.state in ("review", "checking")


def open_account(a):
    return a.state == "active"


def candidate(a):
    x = actual(a)
    token = digest(x)
    return x, token


def request_review(board, a, kind, source, reason):
    item = board.add(
        AgencyReview,
        account=a,
        kind=kind,
        snapshot=source,
        request=reason,
        author=board.req.member,
        revision=a.revision + 1,
    )
    revise(a, revision=item.revision, state="review" if kind == "budget" else "checking")


@register
class Accounts(Board):
    slug = ACCOUNTS
    module = "liner"
    model = AgencyAccount
    noun = "收支档案|Disbursement account"
    title = "船代收支|Disbursements"
    subtitle = (
        "核对港使费、航次收支、预拨与代理佣金|Port costs, voyage accounts, funding and commission"
    )
    states = STATES
    read = READ
    write = FINANCE
    search = (
        "number",
        "reference",
        "principal__name",
        "voyage__voyage",
        "call__port",
        "entries__bill",
        "final_ref",
        "entries__reference",
    )
    filters = {
        "customer": ("principal_id", "entries__party_id"),
        "call": "call_id",
        "voyage": "voyage_id",
        "shipment": "entries__charge__shipment_id",
        "kind": "kind",
        "currency": "currency",
    }
    columns = (
        "档案|Account",
        "委托方|Principal",
        "类型|Scope",
        "船名 / 航次|Voyage",
        "挂靠|Call",
        "结算币|CCY",
        "预拨申请|Funding",
        "决算净额|Net",
        "状态|State",
    )
    select = ("principal", "voyage", "call")

    def row(self, a):
        return [
            link(a, ACCOUNTS, "number", a.reference),
            external(a.principal, "customers", "name"),
            label(TYPES[a.kind]),
            (a.voyage.vessel + " / " + a.voyage.voyage) if a.voyage_id else "",
            a.call.port if a.call_id else "",
            a.currency,
            formatted(a.requested, a.currency),
            formatted(a.balance, a.currency) if a.finalized else "",
            state(a.state, STATES),
        ]

    def display(self, a):
        return render(a)

    def downloads(self, a):
        return {
            f"v{x.revision}": (
                f"核对记录 {x.revision}|Review {x.revision}",
                f"{a.number}-v{x.revision}.json",
            )
            for x in a.reviews.only("revision")
        }

    def download(self, a, key):
        x = a.reviews.get(revision=int(key[1:]))
        return JSONRenderer().render(
            dict(
                snapshot=x.snapshot,
                request=x.request,
                author=x.author.user.username,
                revision=x.revision,
                kind=x.kind,
                status=x.decision,
                reviewer=x.reviewer.user.username if x.reviewer_id else "",
                review=x.review,
                reviewed=x.reviewed_at,
            )
        ), "application/json"

    @command(
        "new",
        "新建船代收支|New disbursement",
        [
            ref("principal", "委托人|Principal", PARTIES),
            text("reference", "委托编号|Mandate reference"),
            choice("kind", "核算范围|Type", TYPES),
            ref("voyage", "航次|Sailing", FLEET, False),
            ref("call", "港口挂靠|Port call", PORTS, False),
            currency("currency", "结算币种|Settlement currency"),
            number(
                "commission",
                "按代收运费提取佣金 %|Commission on collected freight %",
                0,
                100,
                4,
                default=0,
            ),
            proof("委托书与计费依据|Mandate and commission terms", "authority"),
        ],
        create=True,
        style="primary",
        help="按港核算选择实际挂靠，按整船选择航次，杂收支无需指定船舶。|Choose a call for port charges or a voyage for vessel accounts. Sundry charges have neither.",
    )
    def new(self, a, d):
        if d["kind"] == "call":
            c = d["call"]
            ensure(c and (not d["voyage"] or c.voyage_id == d["voyage"].pk), "请核对挂靠与航次。")
            d["voyage"] = c.voyage
        else:
            ensure(
                not d["call"] and (bool(d["voyage"]) == (d["kind"] == "voyage")),
                "请按核算范围选择航次。",
            )
        v = d["voyage"]
        principal = d["principal"]
        if v:
            ensure(
                v.principal_id == principal.pk
                or v.lots.filter(principal=principal, state__in=OCCUPIED).exists(),
                "本航次没有此委托人的有效业务。",
            )
        ensure(
            not self.query().filter(principal=principal, reference=d["reference"]).exists(),
            "此委托编号已经登记。",
        )
        return self.add(AgencyAccount, "DA", prepared_by=self.req.member, **d)

    @command(
        "forecast", "从历史决算估价|Estimate from actuals", when=before, preview=True, style="ai"
    )
    def forecast(self, a, d):
        basis = learn.evidence(a)
        if not basis:
            return suggestions(
                "",
                [],
                "尚无足够的可比项目，至少需要三份同类已确认决算。|At least three comparable confirmed accounts are needed.",
            )
        data = learn.plan(a, basis)
        return suggestions(
            "estimate",
            [
                option(
                    "从常见项目起草|Start with frequent items",
                    "过去最多 36 份同委托人、范围、币种及适用航线和港口的决算。以结算币中位数估列，预拨和退款单独核对。|Median in settlement currency across up to 36 matching accounts. Funding and refunds excluded.",
                    data,
                    [learn.show(basis), learn.sources(basis)],
                )
            ],
            "参考同类委托，可逐项调整。|Review and edit every proposed item.",
        )

    def plan_fields(self, a):
        from dataclasses import replace

        return [
            replace(BUDGET[0], default=a.budget),
            replace(BUDGET[1], default=formatted(a.requested, a.currency)),
            BUDGET[2],
            text("snapshot", "历史来源|History", 64, False, readonly=True),
        ]

    @command(
        "estimate",
        "送审预算|Submit estimate",
        "plan_fields",
        when=before,
        style="primary",
        help="正净额由委托人支付，负净额归还委托人。预拨额单独列示，实际收款时才冲减余额。|Positive due from principal. Negative due to principal. Funds reduce the balance only on actual receipt.",
    )
    def estimate(self, a, d):
        a.budget = ledger.prepare_budget(d["rows"], a.currency)
        a.requested = require_amount(d["requested"], a.currency, positive=False)
        x = budget(a)
        if d["snapshot"]:
            base = learn.evidence(a)
            if not base or digest(base) != d["snapshot"]:
                raise Conflict("历史依据已更新，请重新估价。")
            x["suggestion"] = base
        request_review(self, a, "budget", x, d["evidence"])

    @command(
        "review",
        "复核收支|Review disbursements",
        [
            choice(
                "decision",
                "核定意见|Decision",
                {"accepted": "核准|Approve", "returned": "退回|Return"},
            ),
            proof("复核依据|Review evidence"),
        ],
        when=reviewing,
        roles=LEADS,
        style="primary",
    )
    def review(self, a, d):
        r = revision(a)
        ensure(self.req.member.pk != r.author_id, "请交另一名负责人复核。")
        accepted = d["decision"] == "accepted"
        if accepted:
            ledger.verify(a, r)
        revise(
            r,
            decision=d["decision"],
            reviewer=self.req.member,
            review=d["evidence"],
            reviewed_at=timezone.now(),
        )
        state = {
            "budget": "active" if accepted else "draft",
            "actual": "approved" if accepted else "active",
        }
        revise(a, state=state[r.kind])

    def entry_fields(self, a):
        return [
            choice("side", "收支类型|Type", SIDES),
            choice(
                "budget_line",
                "对应预算行|Budget item",
                {x["key"]: x["key"] + " · " + x["label"] for x in a.budget},
                required=False,
            ),
            text("label", "项目|Item", 140),
            ref("party", "凭单往来单位|Counterparty", PARTIES),
            *(
                [
                    ref("lot", "提单或委托|Bill or booking", LOTS, False),
                    ref("service", "已完成港口服务|Completed service", SERVICE, False),
                    ref("charge", "货代已核销费用|Settled charge", CHARGES, False),
                ]
                if a.voyage_id
                else []
            ),
            text("reference", "原始凭单行号|Unique voucher line"),
            day("occurred", "实收付日|Value date"),
            *FX,
            proof("实收付或计费凭证|Receipt evidence"),
        ]

    @command(
        "capture",
        "登记实际收支|Record movement",
        "entry_fields",
        when=open_account,
        style="primary",
    )
    def capture(self, a, d):
        item = ledger.capture(self, a, dict(dict(lot=None, service=None, charge=None), **d))
        record_event(
            self.req,
            item,
            "capture",
            account=a.number,
            reference=item.reference,
            value=item.value,
            currency=a.currency,
        )

    def void_fields(self, a):
        return [
            choice(
                "entry",
                "原凭单|Original",
                {e.pk: e.reference + " · " + e.label for e in a.entries.filter(voided="")},
            ),
            proof("冲回或归集更正凭据|Correction"),
        ]

    @command(
        "reverse",
        "撤销归集|Reverse movement",
        "void_fields",
        when=lambda a: open_account(a) and a.entries.filter(voided="").exists(),
        roles=LEADS,
        style="danger",
    )
    def reverse(self, a, d):
        item = a.entries.get(pk=d["entry"], voided="")
        revise(item, voided=d["evidence"])
        ledger.check_funds(a)
        record_event(self.req, item, "reverse", account=a.number, reason=d["evidence"])

    @command("compare", "核对决算|Check final account", when=open_account, preview=True, style="ai")
    def compare(self, a, d):
        x, token = candidate(a)
        delta = formatted(warn_delta(x, "balance"), a.currency)
        return suggestions(
            "submit",
            [
                option(
                    x["totals"]["balance"] + " " + a.currency,
                    [
                        f"计入预拨、退回及佣金后，净额较预算变动 {delta}。",
                        f"Change including funding, returns and commission {delta}.",
                    ],
                    dict(snapshot=token),
                    [
                        s
                        for s in [amounts(x), learn.show(learn.evidence(a), x["rows"]), bills(x)]
                        if s
                    ],
                )
            ],
            "保留按票和整份委托的核对结果。|Confirm bill allocations and the full mandate.",
        )

    @command(
        "submit",
        "送审决算|Submit actuals",
        [
            text("snapshot", "核对版本|Version", 64, readonly=True),
            proof("决算依据与差异说明|Reconciliation evidence"),
        ],
        when=open_account,
        style="hidden",
    )
    def submit(self, a, d):
        x, token = candidate(a)
        if token != d["snapshot"]:
            raise Conflict("凭证或收支已变更，请重新核对。")
        request_review(self, a, "actual", x, d["evidence"])

    @command(
        "answer",
        "登记委托方意见|Record principal response",
        [
            choice(
                "decision",
                "结果|Response",
                {"approved": "已确认|Confirmed", "reject": "需修订|Amend"},
            ),
            day("day", "回复日期|Response date"),
            text("reference", "委托方凭证号|Principal reference"),
            proof("确认或退修依据|Evidence"),
        ],
        when=lambda a: a.state == "approved",
        style="primary",
    )
    def finalize(self, a, d):
        r = revision(a)
        ensure(d["day"] <= timezone.localdate(), "回复日不能晚于今天。")
        if d["decision"] == "reject":
            revise(r, decision="withdrawn")
            revise(a, state="active")
            return
        ledger.verify(a, r)
        ensure(
            all(x["date"] <= str(d["day"]) for x in r.snapshot["rows"]), "确认日期早于最末实收付。"
        )
        ensure(
            not self.query().filter(principal=a.principal, final_ref=d["reference"]).exists(),
            "重复的决算凭证。",
        )
        revise(
            a,
            state="final",
            finalized=d["day"],
            final_ref=d["reference"],
            confirmation=d["evidence"],
            balance=Decimal(r.snapshot["totals"]["balance"]),
        )

    @command(
        "correct",
        "退回决算|Reopen final",
        [proof("原核定撤销和修订依据|Withdrawal and correction")],
        roles=LEADS,
        when=lambda a: a.state in ("final", "approved"),
        style="danger",
    )
    def correct(self, a, d):
        record_event(
            self.req,
            a,
            "withdraw_final",
            previous=a.final_ref,
            day=a.finalized,
            confirmation=a.confirmation,
            reason=d["evidence"],
        )
        revise(revision(a), decision="withdrawn")
        revise(a, state="active", finalized=None, final_ref="", confirmation="", balance=0)

    @command(
        "void",
        "撤销委托|Cancel account",
        [proof("撤销依据|Authority")],
        roles=LEADS,
        when=lambda a: a.state in ("draft", "active"),
        style="danger",
    )
    def cancel(self, a, d):
        ensure(not a.entries.filter(voided="").exists(), "请先处理实际收支及预拨余额。")
        revise(a, state="void")

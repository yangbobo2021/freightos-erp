# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Net principal clearing across completed mandates with no duplicate inclusion."""

from collections import defaultdict
from decimal import Decimal

from django.utils import timezone
from rest_framework.renderers import JSONRenderer

from ..access import FINANCE, LEADS, Conflict, record_event, revise
from ..boards.base import (
    Board,
    cell,
    command,
    external,
    group,
    label,
    link,
    option,
    page,
    register,
    route,
    state,
    suggestions,
    table,
)
from ..boards.forms import choice, day, pair, proof, ref, text
from ..boards.freight import PARTIES, currency, digest, ensure, money
from ..money import formatted, require_amount
from .accounts import READ
from .ledger import ACCOUNTS, STATEMENTS, TOTALS
from .models import AgencyAccount, AgencyReview, PrincipalPayment, PrincipalStatement, StatementItem
from .reports import bill_totals, breakdown

STATES = {
    "review": "待复核|Review",
    "approved": "待委托人回执|Awaiting principal",
    "open": "待结算|Open",
    "settled": "已结清|Settled",
    "returned": "已退回|Returned",
}
FIND = [
    ref("principal", "委托人|Principal", PARTIES),
    currency("currency", "结算币|Statement currency"),
    day("start", "决算确认起日|Accounts from"),
    day("end", "决算确认止日|Through"),
]
DIRECTIONS = {"AR": "向委托人收|From principal", "AP": "付委托人|To principal"}


def movement(value):
    return "AR" if value > 0 else "AP"


def options(board, d):
    p = d["principal"]
    code = d["currency"]
    ensure(d["start"] <= d["end"] <= timezone.localdate(), "请核实决算期间。")
    q = AgencyAccount.objects.filter(
        workspace=board.ws,
        principal=p,
        currency=code,
        state="final",
        finalized__range=(d["start"], d["end"]),
    ).order_by("finalized", "pk")
    accounts = list(q[:501])
    ensure(accounts, "没有该期间尚未纳入清算的已确认决算。")
    ensure(len(accounts) <= 500, "单次可纳入五百份委托，请缩短结算期间。")
    source = []
    token = []
    sums = defaultdict(Decimal)
    versions = {
        (r.account_id, r.revision): r
        for r in AgencyReview.objects.filter(
            account__in=accounts, decision="accepted", kind="actual"
        )
    }
    for a in accounts:
        r = versions[(a.pk, a.revision)]
        data = r.snapshot
        ensure(data["principal"] == p.name, "委托人名称已变化，请核实原始决算。")
        totals = data["totals"]
        for k, amount in totals.items():
            sums[k] += Decimal(amount)
        source.append(
            dict(
                id=a.pk,
                number=a.number,
                proof=a.final_ref,
                date=str(a.finalized),
                revision=r.revision,
                **data,
            )
        )
        token.append((a.pk, a.version, a.revision, a.final_ref, formatted(a.balance, code)))
    summary = {k: formatted(v, code) for k, v in sums.items()}
    require_amount(sums["balance"], code, positive=False)
    return (
        accounts,
        dict(
            principal=p.name,
            currency=code,
            start=str(d["start"]),
            end=str(d["end"]),
            items=source,
            totals=summary,
        ),
        digest(p.pk, p.name, code, str(d["start"]), str(d["end"]), token),
    )


def summary(x):
    c = x["currency"]
    return group(
        "委托人收支汇总|Principal statement",
        [
            ("委托人|Principal", x["principal"]),
            ("确认期|Confirmation period", x["start"] + " — " + x["end"]),
            ("结算币|Currency", c),
            *[(v, x["totals"][k]) for k, v in TOTALS.items()],
        ],
    )


def accounts(x):
    return table(
        "跨航次决算|Cleared mandates",
        [
            "档案|Account",
            "船名 / 航次|Vessel / voyage",
            "港口|Port",
            "确认日期|Confirmed",
            "凭证|Authority",
            *TOTALS.values(),
        ],
        [
            [
                cell(r["number"], route(ACCOUNTS, r["id"])),
                " / ".join(filter(None, [r["vessel"], r["voyage"]])),
                r["port"],
                r["date"],
                r["proof"],
                *[r["totals"][k] for k in TOTALS],
            ]
            for r in x["items"]
        ],
    )


def analysis(x):
    groups = defaultdict(lambda: defaultdict(Decimal))
    for r in x["items"]:
        for item in bill_totals(r):
            bucket = groups[(r.get("voyage_id"), r["vessel"], r["voyage"], item["bill"])]
            for k in TOTALS:
                bucket[k] += Decimal(item[k])
    return table(
        "整船及提单核对|Vessel and bill reconciliation",
        ["船名|Vessel", "航次|Voyage", "提单号|Bill", *TOTALS.values()],
        [
            [v, s, b or "—", *[formatted(vals[k], x["currency"]) for k in TOTALS]]
            for (_, v, s, b), vals in groups.items()
        ],
    )


def paid(s):
    return sum((z.amount for z in s.payments.all() if not z.reversal), Decimal(0))


def transition(board, s, status):
    for row in s.items.filter(released=False).select_related("account"):
        if status == "final":
            revise(row, released=True)
        revise(row.account, state=status)
        record_event(board.req, row.account, "statement", statement=s.number, state=status)


def choice_summary(x, code):
    return option(
        x["totals"]["balance"] + " " + x["currency"],
        "正数由委托人支付，负数归还委托人。|Positive is payable by the principal. Negative is paid to them.",
        code,
        [summary(x), accounts(x), analysis(x)],
    )


@register
class Statements(Board):
    module = "liner"
    slug = STATEMENTS
    title = "委托人清算|Principal statements"
    subtitle = "跨航次收支汇总、逐票核对与净额结算|Clear voyage and sundry balances by principal"
    noun = "委托人结算单|Principal statement"
    model = PrincipalStatement
    read = READ
    write = FINANCE
    states = STATES
    select = ("principal", "author__user", "reviewer__user")
    prefetch = ("payments",)
    columns = (
        "结算单|Statement",
        "委托人|Principal",
        "期间|Period",
        "币种|CCY",
        "净额|Net",
        "已收付|Paid",
        "到期日|Due",
        "状态|State",
    )
    filters = {
        "customer": "principal_id",
        "voyage": "items__account__voyage_id",
        "currency": "currency",
    }
    search = (
        "number",
        "principal__name",
        "reference",
        "items__account__number",
        "payments__reference",
    )

    def row(self, s):
        return [
            link(s, STATEMENTS),
            external(s.principal, "customers", "name"),
            str(s.start) + " — " + str(s.end),
            s.currency,
            formatted(s.net, s.currency),
            formatted(paid(s), s.currency),
            s.due,
            state(s.state, STATES),
        ]

    def display(self, s):
        x = s.snapshot
        blocks = [summary(x), accounts(x), analysis(x)]
        cleared = paid(s)
        to_pay = abs(s.net) - cleared if s.state == "open" else Decimal(0)
        footer = pair(
            "请按确认回执核对结算方向、金额和清算日期。|Check the acknowledged direction, amount and date."
        )
        detail = breakdown({"rows": [entry for a in x["items"] for entry in a["rows"]]})
        docs = (
            []
            if s.state in ("review", "returned")
            else [
                dict(title=pair(title), code=s.number, sections=sections, footer=footer)
                for title, sections in [
                    ("收支汇总|Principal summary", blocks),
                    ("收支明细|Detailed statement", [*blocks, detail]),
                ]
            ]
        )
        return page(
            group(
                "核对与结算|Review and clearing",
                [
                    ("委托人|Principal", external(s.principal, "customers", "name")),
                    ("送审人|Requested by", s.author.user.username),
                    ("送审说明|Submission", s.evidence),
                    ("复核人|Reviewer", s.reviewer.user.username if s.reviewer_id else ""),
                    ("复核凭证|Reviewed", s.review),
                    ("到期日|Due", s.due),
                    ("确认日期|Confirmation", s.confirmed),
                    ("确认编号|Reference", s.reference),
                    ("回执或异议|Reply", s.reply),
                ],
            ),
            *blocks,
            detail,
            table(
                "清算流水|Transfers",
                [
                    "凭单|Receipt",
                    "收付方|Side",
                    "日期|Date",
                    "金额|Amount",
                    "参考号|Reference",
                    "凭据|Evidence",
                    "冲回|Reversal",
                ],
                [
                    [
                        p.number,
                        label(DIRECTIONS[p.direction]),
                        p.paid,
                        formatted(p.amount, s.currency),
                        p.reference,
                        p.evidence,
                        p.reversal,
                    ]
                    for p in s.payments.all()
                ],
            ),
            prints=docs,
            metrics=[
                ("委托数量|Accounts", len(x["items"])),
                ("收付方向|Direction", label(DIRECTIONS[movement(s.net)]) if s.net else "—"),
                ("净额|Net", formatted(s.net, s.currency) + " " + s.currency),
                ("未结|Open", formatted(to_pay, s.currency)),
            ],
            extra=dict(
                state=s.state,
                net=formatted(s.net, s.currency),
                paid=formatted(cleared, s.currency),
                open=formatted(to_pay, s.currency),
                accounts=len(x["items"]),
            ),
        )

    def downloads(self, s):
        return (
            {"settlement": ("导出完整清单|Statement data", s.number + ".json")}
            if s.state in ("approved", "open", "settled")
            else {}
        )

    def download(self, s, key):
        return JSONRenderer().render(
            dict(
                number=s.number,
                statement=s.snapshot,
                state=s.state,
                reference=s.reference,
                due=s.due,
            )
        ), "application/json"

    @command(
        "prepare", "按期间核对清算|Reconcile period", FIND, create=True, preview=True, style="ai"
    )
    def prepare(self, s, d):
        records, x, token = options(self, d)
        values = dict(
            principal=d["principal"].pk,
            start=x["start"],
            end=x["end"],
            currency=x["currency"],
            snapshot=token,
        )
        return suggestions(
            "new",
            [choice_summary(x, values)],
            "仅包含指定委托人及币种、期间内确认且未纳入清算的决算。|Only confirmed, unallocated accounts for this principal, currency and period.",
        )

    @command("new", "核对并提交清算|Prepare statement", "new_fields", create=True, style="hidden")
    def new(self, s, d):
        rows, x, token = options(self, d)
        if token != d["snapshot"]:
            raise Conflict("候选决算已变化，请重新核对。")
        ensure(d["due"] >= d["end"], "应付日期不得早于结算期间。")
        s = self.add(
            PrincipalStatement,
            "PS",
            principal=d["principal"],
            start=d["start"],
            end=d["end"],
            currency=d["currency"],
            net=x["totals"]["balance"],
            snapshot=x,
            evidence=d["evidence"],
            author=self.req.member,
            due=d["due"],
        )
        for a in rows:
            self.add(StatementItem, account=a, statement=s, value=a.balance)
            revise(a, state="allocated")
            record_event(self.req, a, "allocate", statement=s.number)
        return s

    def new_fields(self, s):
        from dataclasses import replace

        return [
            *[replace(f, readonly=True) for f in FIND],
            text("snapshot", "候选版本|Version", 64, readonly=True),
            day("due", "结算到期日|Due"),
            proof("送审依据|Evidence"),
        ]

    @command(
        "review",
        "复核委托人清算|Review statement",
        [
            choice(
                "decision", "意见|Decision", {"approved": "通过|Approve", "returned": "退回|Return"}
            ),
            proof("复核证据|Review"),
        ],
        when=lambda s: s.state == "review",
        roles=LEADS,
        style="primary",
    )
    def review(self, s, d):
        ensure(s.author_id != self.req.member.pk, "由另一名负责人复核。")
        if d["decision"] == "returned":
            transition(self, s, "final")
        else:
            ensure(
                s.principal.active and s.principal.name == s.snapshot["principal"],
                "委托人资料变化，请退回。",
            )
        revise(s, state=d["decision"], review=d["evidence"], reviewer=self.req.member)

    @command(
        "ack",
        "核对清算回执|Acknowledge statement",
        [
            choice(
                "decision",
                "结果|Result",
                {"confirm": "确认|Confirmed", "reject": "异议，退回|Return"},
            ),
            day("confirmed", "回执日期|Confirmed on"),
            text("reference", "凭证编号|Reference"),
            proof("委托人授权或异议|Evidence"),
        ],
        when=lambda s: s.state == "approved",
        style="primary",
    )
    def answer(self, s, d):
        ensure(
            not self.query().filter(principal=s.principal, reference=d["reference"]).exists(),
            "同一委托方凭证号重复。",
        )
        ensure(s.end <= d["confirmed"] <= timezone.localdate(), "请核对回执日期及结算期间。")
        accepted = d["decision"] == "confirm"
        status = "returned"
        if accepted:
            status = "open" if s.net else "settled"
            if not s.net:
                transition(self, s, "settled")
        else:
            transition(self, s, "final")
        revise(
            s, state=status, reference=d["reference"], confirmed=d["confirmed"], reply=d["evidence"]
        )

    @command(
        "pay",
        "登记清算款|Record transfer",
        [
            choice("direction", "清算方向|Direction", DIRECTIONS),
            day("paid", "收付日|Value date"),
            money("amount", "实收付金额|Transferred"),
            text("reference", "银行参考号|Bank reference"),
            proof("实际收付依据|Transfer evidence"),
        ],
        when=lambda s: s.state == "open",
        style="primary",
    )
    def pay(self, s, d):
        ensure(d["direction"] == movement(s.net), "请核实方向与委托人应付净额。")
        ensure(s.confirmed <= d["paid"] <= timezone.localdate(), "请核实清算回执和收付日期。")
        value = require_amount(d["amount"], s.currency)
        remaining = abs(s.net) - paid(s)
        ensure(value <= remaining, "清算金额超过未结金额。")
        ensure(
            not PrincipalPayment.objects.filter(
                workspace=self.ws,
                currency=s.currency,
                reference=d["reference"],
                direction=d["direction"],
            ).exists(),
            "本币种和方向的银行参考号重复。",
        )
        p = self.add(
            PrincipalPayment, "PP", actor=self.req.member, statement=s, currency=s.currency, **d
        )
        record_event(
            self.req,
            p,
            "transfer",
            statement=s.number,
            reference=p.reference,
            amount=p.amount,
            currency=p.currency,
        )
        if remaining == value:
            transition(self, s, "settled")
            revise(s, state="settled")

    def reversal_fields(self, s):
        return [
            choice(
                "transfer",
                "流水|Receipt",
                {
                    p.pk: p.reference + " · " + formatted(p.amount, s.currency)
                    for p in s.payments.filter(reversal="")
                },
            ),
            proof("原款撤销回执|Reversal evidence"),
        ]

    @command(
        "reverse",
        "冲回清算|Reverse transfer",
        "reversal_fields",
        roles=LEADS,
        style="danger",
        when=lambda s: s.state in ("open", "settled") and s.payments.filter(reversal="").exists(),
    )
    def reverse(self, s, d):
        p = s.payments.get(pk=d["transfer"], reversal="")
        revise(p, reversal=d["evidence"], reversed_by=self.req.member, reversed_at=timezone.now())
        record_event(self.req, p, "reverse", statement=s.number, reason=p.reversal)
        if s.state == "settled":
            transition(self, s, "allocated")
            revise(s, state="open")

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Financial decisions are grouped at the level of the action that clears them."""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from urllib.parse import urlencode

from ..access import FINANCE, LEADS
from ..billing.accruals import status_as_of
from ..billing.collection import account_sources
from ..billing.models import (
    BillCredit,
    CostAccrual,
    CreditControl,
    FreightBill,
    FundsOrder,
    PeriodReview,
    ReservedPayment,
)
from ..billing.open_balances import open_items
from ..money import formatted
from ..opening.models import OpeningBatch, OpeningReturn
from ..payables.models import SupplierCorrection
from ..payables.views import packets


def finance(ctx):
    if ctx.role not in FINANCE:
        return
    member = ctx.req.member
    ws = ctx.ws
    from .feecheck import requests

    yield from requests(ctx)
    for batch in (
        OpeningBatch.objects.filter(workspace=ws, kind="balances", state="pending")
        .exclude(preparer=member)
        .only("number", "system", "summary", "cutoff")
        .iterator()
    ):
        yield ctx.signal(
            batch,
            "balance-import",
            "money",
            "复核期初往来|Review opening balances",
            f"/opening-balances/{batch.pk}",
            (
                f"{batch.system} · {batch.summary['count']} 行待复核",
                f"{batch.system} · {batch.summary['count']} lines to verify",
            ),
            "核实原件与各币种应收、应付未结总额，确认交接日。|Reconcile residuals by currency and direction against the original. Check the cutover date.",
            priority=1,
            review=True,
            refs=[batch.cutoff, batch.system, *[x["currency"] for x in batch.summary["totals"]]],
        )
    for item in (
        OpeningReturn.objects.filter(workspace=ws, state="pending")
        .exclude(preparer=member)
        .select_related("line")
        .iterator()
    ):
        yield ctx.signal(
            item,
            "balance-return",
            "money",
            "复核期初转回|Review balance return",
            f"/opening-balances/{item.line.batch_id}",
            "已暂停这笔账的核销。|Settlement of this line is on hold.",
            "核实原件、转回日、收付款与申请事由。|Check the original line, return date, payments and reason.",
            priority=1,
            review=True,
            refs=[item.line.invoice, item.line.currency, item.effective_on],
        )
    if ctx.role in LEADS:
        for period in PeriodReview.objects.filter(workspace=ws, state="pending").exclude(
            applicant=member
        ):
            close = period.operation == "close"
            yield ctx.signal(
                period,
                "period",
                "money",
                "复核锁账申请|Review period close"
                if close
                else "复核账期重开|Review period reopening",
                f"/periods/{period.pk}",
                "申请锁定全部原币，待另一位主管核实。|A separate manager must verify the close across all currencies."
                if close
                else "原锁定继续生效，重开需由另一位主管复核。|The cutoff stays in effect until a separate manager approves.",
                "核对原币余额、推定日期及申请依据。|Review balances, inferred dates and supporting evidence."
                if close
                else "核对补录范围、原版和恢复后的截止日。|Check the late entries, original copy and proposed cutoff.",
                priority=1,
                review=True,
                refs=[period.through, *[x["currency"] for x in period.summary["books"]]],
            )
    for b in (
        FreightBill.objects.filter(workspace=ws, state__in=("review", "returned", "draft"))
        .exclude(state="review", preparer=member)
        .iterator()
    ):
        reviewing = b.state == "review"
        yield ctx.signal(
            b,
            "bill",
            "money",
            "复核账单|Review bill"
            if reviewing
            else "修订退回账单|Revise returned bill"
            if b.state == "returned"
            else "账单草稿待送审|Prepare bill",
            f"/bills/{b.pk}",
            "待另一位财务人员独立复核。|An independent review is required."
            if reviewing
            else "尚未开立，需核对本版费用和依据。|Check this edition before issue.",
            "复核原始凭据、费用分摊、税额和到期日。|Check sources, allocations, tax and due date.",
            customer=b.party,
            priority=1 if reviewing or b.due_on <= ctx.today else 2,
            due=b.due_on,
            review=reviewing,
            owner=None if reviewing else b.preparer_id,
            refs=[b.direction, b.currency, b.reference],
        )
    for c in (
        BillCredit.objects.filter(workspace=ws, state="pending", supplier_note=None)
        .exclude(prepared=member)
        .select_related("bill")
        .iterator()
    ):
        yield ctx.signal(
            c,
            "credit",
            "money",
            "复核账单更正|Review correction",
            f"/bills/{c.bill_id}",
            "原账单等待另一人确认更正。|A second reviewer must check the change.",
            "核对原单、已核销金额和更正后余额。|Compare original, applied payments and revised balance.",
            priority=1,
            customer=c.bill.party,
            review=True,
            refs=[c.bill.number, c.reference, c.bill.reference],
        )
    notes = (
        SupplierCorrection.objects.filter(workspace=ws, state="pending")
        .exclude(actor=member)
        .select_related("source")
        .defer("source__data", "source__text", "source__scanned")
        .prefetch_related("bill_credits__bill")
    )
    for note in notes.iterator(chunk_size=100):
        credits = list(note.bill_credits.all())
        links = [c.bill.number for c in credits]
        yield ctx.signal(
            note.source,
            "supplier_credit",
            "money",
            "复核供应商贷项|Review supplier credit",
            f"/payables/{note.source_id}",
            [
                f"同一份凭据涉及 {len(links)} 张原账单，须整批处理。",
                f"One source covers {len(links)} bills. Review them together.",
            ],
            "对照原件逐行复核，整份批准或退回。|Check each line, then approve or return the entire note.",
            priority=1,
            review=True,
            _duty_target=note.pk,
            customer=credits[0].bill.party if credits else "",
            refs=[note.source.filename, *links, *[c.reference for c in credits]],
        )
    for p in packets().filter(workspace=ws, archived_reason="", linked=False).iterator():
        yield ctx.signal(
            p,
            "supplier",
            "money",
            "核对贷项原件|Check credit note"
            if p.kind == "credit"
            else "核对应付原件|Check supplier bill",
            f"/payables/{p.pk}",
            "尚未匹配到有效账单。|Source has no active posting.",
            "核对金额方向并匹配原账单。|Check signs and match the original bill."
            if p.kind == "credit"
            else "核对原件并匹配应付预估。|Match source lines against expected costs.",
            owner=p.actor_id,
            title=p.filename,
            customer=p.extracted.get("vendor"),
            refs=[p.extracted.get("reference")],
        )
    for o in (
        FundsOrder.objects.filter(workspace=ws, state__in=("review", "approved"))
        .exclude(state="review", applicant=member)
        .iterator()
    ):
        reviewing = o.state == "review"
        yield ctx.signal(
            o,
            "funds",
            "money",
            "复核资金申请|Review funds request" if reviewing else "核对银行凭据|Verify bank proof",
            f"/funds/{o.pk}",
            "资金申请待独立复核。|Request awaits independent review."
            if reviewing
            else "批复已通过，尚未登记实际收付。|Approved, but no bank entry recorded.",
            "核对收付方向、凭据、金额和原单。|Verify direction, evidence, amount and source."
            if reviewing
            else "核实真实发生的银行流水再登记。|Record only an actual bank transaction.",
            priority=0 if o.planned_on < ctx.today else 1,
            review=reviewing,
            owner=None if reviewing else o.applicant_id,
            customer=o.party,
            due=o.planned_on,
            refs=[o.direction, amount(o.currency, o.amount)],
        )
    for a in (
        CreditControl.objects.filter(workspace=ws, state="review")
        .exclude(applicant=member)
        .iterator()
    ):
        yield ctx.signal(
            a,
            "limit",
            "money",
            "复核授信申请|Review credit application",
            f"/credit/{a.pk}",
            "尚未批准的授信不能用于放行。|Pending approval does not authorize release.",
            "核对最新敞口和例外范围。|Check current exposure and the scope of exceptions.",
            priority=1,
            review=True,
            customer=a.customer_name,
            refs=[a.currency],
        )
    for a in (
        CostAccrual.objects.filter(workspace=ws, state="open").select_related("charge").iterator()
    ):
        _, due, _ = status_as_of(a, ctx.today)
        if due <= ctx.today:
            yield ctx.signal(
                a,
                "accrual",
                "money",
                "追踪未核销预提|Check open accrual",
                f"/accruals?charge={a.charge_id}",
                "已到预计收票日，仍有未核销预提。|The expected supplier invoice date has been reached.",
                "核实收票情况或登记已确认的新日期。|Check for a supplier invoice or record a revised date.",
                priority=1,
                due=due,
                owner=a.actor_id,
                customer=a.charge.party,
                refs=[a.charge.number, amount(a.charge.currency, a.amount)],
            )
    yield from incoming_receipts(ctx)
    yield from statement_issues(ctx)
    yield from disputes(ctx)
    yield from payables(ctx)
    yield from collections(ctx)


def amount(code, value):
    return f"{code} {formatted(value, code)}"


def incoming_receipts(ctx):
    from ..portal.models import ReceiptAdvice

    for a in (
        ReceiptAdvice.objects.filter(workspace=ctx.ws, state="pending")
        .defer("data", "text", "assessment", "capture")
        .select_related("portal__customer", "captured_for")
        .iterator()
    ):
        amount_text = amount(a.currency, a.amount)
        yield ctx.signal(
            a,
            "receipt_advice",
            "money",
            "核实客户付款通知|Verify customer payment",
            f"/receipts/{a.pk}",
            [
                f"客户报付 {amount_text}，尚未核对到账。",
                f"{amount_text} reported by payer, unverified.",
            ],
            "先核对银行凭据与已有流水，再关联或登记收款。|Check bank evidence and existing entries before linking or posting.",
            priority=1,
            customer=a.customer.name,
            refs=[a.reference, a.currency],
        )


def statement_issues(ctx):
    from ..portal.models import StatementDelivery

    for d in (
        StatementDelivery.objects.filter(workspace=ctx.ws, status="issue")
        .select_related("statement", "actor")
        .defer("statement__payload", "original")
        .iterator()
    ):
        st = d.statement
        yield ctx.signal(
            d,
            "statement_issue",
            "money",
            "核对客户对账差异|Review statement discrepancy",
            f"/statements/{st.pk}",
            [
                f"{st.from_on} – {st.as_of} · {st.currency}",
                f"{st.from_on} – {st.as_of} · {st.currency}",
            ],
            "核对期末与最新账目，答复客户或发布更正版。|Reconcile the saved period against new activity and respond.",
            customer=st.party,
            priority=1,
            owner=d.actor_id if d.actor.active and d.actor.role in FINANCE else None,
            refs=[st.number, st.currency],
        )


def disputes(ctx):
    from django.db.models import OuterRef, Subquery

    from ..billing.models import BillContact

    last = BillContact.objects.filter(bill=OuterRef("bill_id"), event="disputed").order_by("-pk")
    for x in (
        BillContact.objects.filter(
            pk=Subquery(last.values("pk")[:1]),
            workspace=ctx.ws,
            bill__state="held",
            bill__direction="AR",
        )
        .select_related("bill", "owner")
        .iterator()
    ):
        b = x.bill
        yield ctx.signal(
            b,
            "bill_dispute",
            "money",
            "处理应收异议|Resolve invoice dispute",
            f"/bills/{b.pk}",
            "客户异议待核实，整单暂停核销。|A customer dispute blocks settlement.",
            "查验原始凭据，核对是否需更正并答复客户。|Check the source, review credit needs and respond.",
            customer=b.party,
            priority=0 if x.due_on and x.due_on <= ctx.today else 1,
            due=x.due_on,
            owner=x.owner_id if x.owner and x.owner.active and x.owner.role in FINANCE else None,
            refs=[b.reference, b.currency],
            held=True,
            proposal=dict(bill=b.pk),
        )


def payables(ctx):
    held = {}
    lines = defaultdict(list)
    reserved = ReservedPayment.objects.filter(active=True, workspace=ctx.ws).values("charge_id")
    # A reserved payment has its own review or posting. Do not prompt a
    # second payment. Use live residual balances, never invoice face value.
    for charge, balance, hold in open_items(ctx.ws, side="AP", due_on__lte=ctx.today):
        if balance <= 0:
            continue
        bill = charge.bill
        if bill and bill.state == "adjusting":
            continue
        dest = bill or charge
        target = f"/bills/{dest.pk}" if bill else f"/charges/{dest.pk}"
        held[target] = bool(hold)
        lines[target].append((dest, charge, balance))
    if not lines:
        return
    active = {x["charge_id"] for x in reserved}
    for path, rows in lines.items():
        available = [r for r in rows if r[1].pk not in active]
        if not available:
            continue
        dest, first, _ = available[0]
        value = sum((v for _, _, v in available), Decimal(0))
        total = amount(first.currency, value)
        blocked = held[path]
        yield ctx.signal(
            dest,
            "overdue",
            "money",
            "应付暂停核销|AP on hold" if blocked else "应付到期核对|Verify payable",
            path,
            [
                f"未核销且未申请付款的 {len(available)} 项共 {total}。",
                f"{len(available)} unreserved items total {total}.",
            ],
            "先处理异议和原单状态，暂缓付款。|Resolve the hold before payment."
            if blocked
            else "核对到期日、未付额和付款审批要求。|Check due date, outstanding balance and payment approval.",
            priority=1,
            due=first.due_on,
            customer=first.party,
            refs=[first.invoice, *[c.number for _, c, _ in available]],
            held=blocked,
            **({"proposal": dict(bill=dest.pk)} if path.startswith("/bills/") else {}),
        )


ADVICE = {
    "contact": "跟进到期应收|Follow up receivables",
    "escalate": "升级逾期应收|Escalate receivables",
    "reconcile": "核查收款差异|Reconcile receipts",
    "assign": "重新分配催收|Reassign collection",
    "close": "确认结清|Confirm settlement",
    "wait": "核对约定进度|Check scheduled follow-up",
    "monitor": "核对跟进日期|Review scheduled contact",
}


def collections(ctx):
    from types import SimpleNamespace

    for card, rows, last in account_sources(ctx.ws):
        action = card["advice"]["action"]
        if action == "done" or (action in ("monitor", "wait") and not card["due"]):
            continue
        if not last and not rows:
            continue
        source = last or SimpleNamespace(pk=rows[0]["id"], number=rows[0]["number"])
        party = card["party"]
        code = card["currency"]
        path = "/collections?" + urlencode(dict(party=party, code=code))
        why = [
            f"可催 {code} {card['collectible']} · 暂停 {card['held']}",
            f"Collectible {code} {card['collectible']} · On hold {card['held']}",
        ]
        if action == "escalate" and card["advice"]["reason"] == "missed":
            why = [
                "约定日已过，银行到账未达承诺金额。",
                "Receipt below the promised amount after the agreed date.",
            ]
        selected = next((r["bill"] for r in rows if r["bill"] and r["collectible"]), None) or next(
            (r["bill"] for r in rows if r["bill"]), None
        )
        follow = card["follow_on"] or next((r["due_on"] for r in rows if r["collectible"]), None)
        yield ctx.signal(
            source,
            "collection",
            "money",
            ADVICE[action],
            path,
            why,
            "核对承诺、往来记录和实际到账后更新跟进。|Verify commitments and actual receipts before updating follow-up.",
            priority=min(card["rank"], 1),
            _duty_target=rows[0]["id"] if rows else 0,
            owner=card["owner"],
            customer=party,
            due=date.fromisoformat(follow) if follow else None,
            refs=[code, *[r["invoice"] for r in rows]],
            **({"proposal": dict(bill=selected)} if selected else {}),
        )

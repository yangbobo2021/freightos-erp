# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Calculate and explain one shipment's revenue pool without mixing currencies."""

from collections import defaultdict
from decimal import Decimal

from django.utils import timezone

from ..access import Conflict, record_event, revise
from ..boards.base import group, label, table
from ..boards.freight import amount_text, digest, ensure
from ..charge_sources import issue, withdraw
from ..models import Charge
from ..money import cash, distribute, formatted, require_amount
from ..records import ensure_open
from . import bills
from .common import current, touch
from .models import HubPosting

BASIS = {
    "job": "每票|Shipment",
    "kg": "原毛重 kg|Booked kg",
    "cbm": "原体积 m³|Booked m³",
    "unit": "原件数|Booked pieces",
    "final": "末站交接件数|Final pieces",
    "leg": "实际分段|Legs",
    "visit": "服务方作业站数|Provider stops",
}
BURDEN = {
    "income": "客户应收|Customer revenue",
    "pool": "共同成本|Shared cost",
    "firm": "本公司承担|Own expense",
    "agent": "代理承担|Agent expense",
}
LOSS = {"weight": "同比分亏|Allocate by share", "firm": "公司承担亏损|Company absorbs"}
REVIEW = {"approve": "同意|Approve", "reject": "退回|Reject"}
STATUS = {
    "review": "待复核|In review",
    "issued": "已出账|Posted",
    "rejected": "已退回|Rejected",
    "void": "已撤回|Withdrawn",
}


def positions(t):
    partners = list(t.partners.select_related("agent").order_by("id"))
    return [
        (0, "本公司", 10000 - sum(e.points for e in partners)),
        *[(e.agent_id, e.agent.name, e.points) for e in partners],
    ]


def rates(t):
    return t.rates.select_related("provider", "bearer").order_by("id")


def price(terms, plan, income=None, clearing=None):
    job = plan.shipment
    ensure_open(job)
    ensure(terms.state == "active" and plan.state == "done", "请选择生效协议和已完成的联运计划。")
    ensure(
        not plan.clearings.filter(state__in=["review", "issued"])
        .exclude(pk=clearing and clearing.pk)
        .exists(),
        "该计划已经在结算。",
    )
    ensure(
        all(
            getattr(terms, k) == getattr(job, k)
            for k in ("origin", "destination", "direction", "mode")
        )
        and (not terms.client_id or terms.client_id == job.customer_id)
        and (not terms.category or terms.category == job.category),
        "客户、货类或线路与协议不匹配。",
    )
    rows = current(plan)
    ensure(rows and all(r.state == "done" for r in rows), "联运计划缺少实际交接。")
    departed = timezone.localdate(rows[0].leg.departed_at)
    ensure(terms.valid <= departed <= terms.expiry, "实际启运日期不在合同有效期内。")
    code = terms.currency
    members = positions(terms)
    agents = {r.agent_id for r in terms.partners.select_related("agent") if r.agent.active}
    stops = [rows[0].run.start.agent_id] + [r.run.end.agent_id for r in rows]
    ensure(
        agents.issubset(stops) and len(agents) == len(members) - 1,
        "协议包含未参与交接或已停用的代理。",
    )
    names = {i: name for i, name, _ in members}
    qty = {
        "job": 1,
        "kg": job.weight,
        "cbm": job.volume,
        "final": rows[-1].forwarded,
        "unit": job.packages,
        "leg": len(rows),
    }

    def fmt(v):
        return formatted(require_amount(v, code, positive=False), code)

    sales = pooled = Decimal(0)
    incurred = defaultdict(Decimal)
    provided = defaultdict(Decimal)
    fees = []
    for r in rates(terms):
        units = stops.count(r.provider_id) if r.basis == "visit" else qty[r.basis]
        total = max(r.minimum, cash(r.rate * units, code))
        if r.account == "income":
            sales += total
        else:
            provided[r.provider_id] += total
            if r.account == "pool":
                pooled += total
            else:
                incurred[r.bearer_id or 0] += total
        fees.append(
            {
                "item": r.name,
                "basis": r.basis,
                "account": r.account,
                "provider": names.get(r.provider_id, ""),
                "bearer": names.get(r.bearer_id, ""),
                "quantity": amount_text(units),
                "rate": amount_text(r.rate),
                "minimum": fmt(r.minimum),
                "amount": fmt(total),
            }
        )
    require_amount(sales, code)
    profit = sales - pooled
    if profit < 0 and terms.loss == "firm":
        allocation = [profit] + [Decimal(0)] * (len(members) - 1)
    else:
        allocation = distribute(profit, [e[2] for e in members], code)
    shares = []
    for (party, name, points), value in zip(members, allocation, strict=True):
        net = value - incurred[party]
        shares.append(
            {
                "id": party,
                "name": name,
                "points": points,
                "gross": fmt(value),
                "own": fmt(incurred[party]),
                "expense": fmt(provided[party]),
                "profit": fmt(net),
                "balance": fmt(net + provided[party]),
            }
        )
    ensure(sum(Decimal(a["balance"]) for a in shares) == sales, "应收付与本公司留存不平。")
    same = Charge.objects.filter(
        shipment=job,
        direction="AR",
        currency=code,
        amount=sales,
        party=job.customer_name,
        pass_through=False,
    ).exclude(state="void")
    if income:
        from ..charge_sources import payable

        payable(income)
        ensure(
            same.filter(
                pk=income.pk,
                state__in=("invoiced", "paid"),
                dwell_share__isnull=True,
                hub_posting__isnull=True,
            ).exists(),
            "既有应收的货主、币种、金额或状态不符。",
        )
        ensure(
            not income.hub_sources.exclude(pk=clearing and clearing.pk)
            .filter(state__in=["review", "issued"])
            .exists(),
            "应收已用于其他结算。",
        )
    else:
        ensure(not same.exists(), "已有等额应收，请先核对并关联已登记的对应账单。")
    report = {
        "fees": fees,
        "departed": str(departed),
        "shares": shares,
        "revenue": fmt(sales),
        "pool": fmt(pooled),
        "margin": fmt(profit),
        "retained": shares[0]["balance"],
        "client": job.customer_name,
        "code": code,
    }
    return report, digest(
        report, terms.pk, terms.version, plan.pk, plan.version, income.pk if income else None
    )


def split(old, inputs, code):
    baseline = {r["id"]: Decimal(r["profit"]) for r in old["shares"]}
    new = dict(baseline)
    used = set()
    for x in inputs:
        key = x["agent"].pk
        ensure(key in new and key not in used, "代理必须属于本单且不可重复。")
        new[key] = require_amount(x["amount"], code, positive=False)
        used.add(key)
    new[0] = sum(baseline.values()) - sum(v for k, v in new.items() if k)
    ensure(new != baseline, "调整后的分润未变化。")
    result = []
    for s in old["shares"]:
        i = s["id"]
        val = require_amount(new[i], code, positive=False)
        diff = require_amount(val - baseline[i], code, positive=False)
        result.append(
            {
                **s,
                "before": s["profit"],
                "profit": formatted(val, code),
                "change": formatted(diff, code),
                "balance": formatted(
                    require_amount(val + Decimal(s["expense"]), code, positive=False), code
                ),
            }
        )
    return {**old, "shares": result, "retained": result[0]["profit"]}


def settled(clearing):
    last = clearing.changes.filter(state="issued").order_by("-pk").first()
    return last.report if last else clearing.report


def report_sections(data):
    cols = [
        "参与方|Party",
        "万分比|bps",
        "初分|Allocated",
        "专项自担|Own cost",
        "服务费|Service income",
    ]
    changed = "change" in data["shares"][0]
    if changed:
        cols.extend(["调整前|Prior", "增减|Change"])
    cols.extend(["净利润|Profit", "结余|Balance"])
    parts = []
    for s in data["shares"]:
        parts.append(
            [
                s["name"] if s["id"] else label("本公司|Our firm"),
                s["points"],
                s["gross"],
                s["own"],
                s["expense"],
                *([s["before"], s["change"]] if changed else []),
                s["profit"],
                s["balance"],
            ]
        )
    return [
        group(
            "结算测算|Clearing",
            [
                ("启运日|Departure", data["departed"]),
                ("币种|Currency", data["code"]),
                ("客户|Client", data["client"]),
                ("客户应收|Revenue", data["revenue"]),
                ("共同成本|Shared costs", data["pool"]),
                ("共同盈亏|Pool margin", data["margin"]),
                ("本公司留存|Retained", data["retained"]),
            ],
        ),
        table(
            "代理正数应付、负数应收|Partner balances · positive payable, negative receivable",
            cols,
            parts,
        ),
        table(
            "服务明细|Itemization",
            [
                "项目|Item",
                "服务方|Provider",
                "承担|Account",
                "指定承担|On account of",
                "方式|Basis",
                "计量|Units",
                "费率|Rate",
                "最低|Minimum",
                "金额|Total",
            ],
            [
                [
                    v["item"],
                    v["provider"],
                    label(BURDEN[v["account"]]),
                    v["bearer"],
                    label(BASIS[v["basis"]]),
                    v["quantity"],
                    v["rate"],
                    v["minimum"],
                    v["amount"],
                ]
                for v in data["fees"]
            ],
        ),
    ]


def post(board, r, change=None):
    src = change or r
    job = r.plan.shipment
    ensure_open(job)
    report = src.report
    if not change:
        check, stamp = price(r.terms, r.plan, r.income, r)
        if stamp != r.snapshot or check != report:
            raise Conflict("结算依据已变更，请退回重新测算。")

    day = bills.verify(board, r, change)
    batch = []
    for party, name, amount in bills.parties(job, report, change=bool(change), income=r.income_id):
        side = "AP" if amount > 0 else "AR"
        title = "Hub adjustment" if change else "Hub settlement"
        charge = issue(
            board,
            src,
            job,
            side,
            name,
            title + " · " + src.number,
            report["code"],
            abs(amount),
            src.reference,
            src.due,
            issue_on=day,
        )
        posting = board.add(HubPosting, clearing=r, change=change, charge=charge, party_id=party)
        if day:
            batch.append(bills.bind(board, src, posting, day))
    bills.finalize(board.req, batch)
    touch(board.req, job, "hub_settled", source=src.number)
    if change:
        record_event(board.req, change, "issued", r.number)
    revise(src, state="issued")


def reverse(board, r, change, proof):
    src = change or r
    if src.billing:
        return bills.request_void(board, r, change, proof)
    ensure_open(r.plan.shipment)
    for p in r.postings.filter(change=change).select_related("charge__shipment"):
        withdraw(board, src, p.charge, proof)
    revise(src, state="void", void_reason=proof)
    if change:
        record_event(board.req, change, "withdraw", r.number, reason=proof)
    touch(board.req, r.plan.shipment, "hub_withdrawal", source=src.number)

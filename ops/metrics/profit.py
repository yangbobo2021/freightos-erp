# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reconcile projected job results to live, effective charges and signed tax changes."""

from collections import defaultdict
from decimal import Decimal

from django.db.models import Subquery
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .. import pricing
from ..billing.models import AccountEntry
from ..localization import message as localized
from ..models import Charge, Quote, Stage
from ..money import formatted
from ..opening.dates import opened
from ..report_read import consistent_read
from .charges import (
    billed_lines,
    charge_taxes,
    dimensions,
    job_ref,
    service_evidence,
    settled_lines,
)
from .definitions import JOBS, Fact, Measure, Report, count, dim, extra
from .jobs import DATES, day, job_links, jobs
from .jobs import dimensions as shipment_dims
from .valuation import UNIT

ZERO = Decimal(0)
COST_DIMS = ("party", "side", "item", "currency", "pass_through", "service_case", "job", *JOBS)


def amount(key, title, note="", observed=False):
    return Measure(key, title, UNIT, mode="observed" if observed else "sum", note=note)


def tagged(code, x):
    return code + " " + formatted(x, code)


def charge_set(ws, q):
    rows = Charge.objects.filter(workspace=ws, opening_balance__isnull=True).exclude(state="void")
    if not q.money.sheet:
        rows = rows.filter(currency=q.money.target)
    return rows


@consistent_read
def native_profit(ws, job=None):
    """Match the profit report by shipment, or for jobs opened month to date."""
    fees = (
        Charge.objects.filter(
            workspace=ws,
            shipment__isnull=False,
            pass_through=False,
        )
        .exclude(state="void")
        .exclude(shipment__stage=Stage.CANCELLED)
    )
    if job:
        fees = fees.filter(shipment=job)
    else:
        today = timezone.localdate()
        fees = fees.annotate(opened=opened("shipment__")).filter(
            opened__range=(today.replace(day=1), today)
        )
    result = defaultdict(lambda: {"AR": ZERO, "AP": ZERO})
    for c, tax in charge_taxes(fees):
        result[c.currency][c.direction] += c.amount - tax
    return {
        code: dict(
            revenue=formatted(both["AR"], code),
            cost=formatted(both["AP"], code),
            profit=formatted(both["AR"] - both["AP"], code),
        )
        for code, both in sorted(result.items())
    }


def split(c, tax, money):
    gross = money.amount(c.amount, c.currency)
    vat = money.amount(tax, c.currency)
    attrs = [
        extra(
            "费用|Charge",
            f"{c.number} · {c.item} · {c.direction} · {tagged(c.currency, c.amount)}",
            f"/charges/{c.pk}",
        )
    ]
    if c.bill_id:
        attrs.append(extra("关联账单|Related bill", c.bill_ref, f"/bills/{c.bill_id}"))
    elif c.invoice:
        attrs.append(extra("账单号|Invoice", c.invoice))
    if c.accrued:
        attrs.append(extra("预提|Accrual", c.accrued, "/accruals"))
    if tax:
        attrs.append(extra("其中税额|Included tax", tagged(c.currency, tax)))
    if money.sheet or tax:
        attrs.append(extra("折算净额|Net in report currency", tagged(money.target, gross - vat)))
    return gross, vat, attrs


def settlement_values(c, gross, vat, payments, today, money):
    billed = c.state != "estimated"
    paid = money.amount(payments, c.currency)
    unpaid = gross - paid if billed else ZERO
    late = unpaid if c.due_on and c.due_on < today else ZERO
    if unpaid < 0 or (billed and not c.due_on):
        raise ValidationError(localized("请核对到期日和收付记录 {0}", c.number))
    estimate = money.amount(c.estimate, c.currency) if billed and c.bill_id else None
    data = dict(
        accrued=gross if c.accrued else ZERO,
        estimate=estimate,
        variance=gross - estimate if estimate is not None else None,
        pass_amount=gross if c.pass_through else ZERO,
        ar_tax=vat if c.direction == "AR" else ZERO,
        ap_tax=vat if c.direction == "AP" else ZERO,
        net_sale=gross - vat if c.direction == "AR" and not c.pass_through else ZERO,
        net_cost=gross - vat if c.direction == "AP" and not c.pass_through else ZERO,
    )
    for side in ("AR", "AP"):
        if side == c.direction:
            data.update(
                {
                    "estimated_" + side: ZERO if billed else gross,
                    "billed_" + side: gross if billed else ZERO,
                    "settled_" + side: paid,
                    "unpaid_" + side: unpaid,
                    "overdue_" + side: late,
                }
            )
    return data


def cost_rows(ws, q):
    fees = charge_set(ws, q)
    if q.by == "created":
        field = "created_at"
    elif q.by == "due":
        field = "due_on"
    else:
        issued = AccountEntry.objects.filter(
            workspace=ws, event="invoice", **q.window("effective_on")
        )
        fees = fees.filter(pk__in=Subquery(issued.values("charge_id")))
        field = ""
    if field:
        fees = fees.filter(**q.window(field, q.by == "created"))
    for c, tax, issued, payments in settled_lines(ws, fees):
        j = job_ref(c)
        gross, vat, attrs = split(c, tax, q.money)
        service_evidence(c, attrs)
        data = settlement_values(c, gross, vat, payments, q.today, q.money)
        if issued:
            attrs.append(
                extra(
                    "推定开账日|Inferred issue" if issued.postings__inferred else "开账日|Issued",
                    issued.postings__effective_on,
                )
            )
        if c.due_on:
            attrs.append(extra("到期日|Due", c.due_on))
        if j:
            attrs.append(extra("单票|Shipment", j.number, f"/shipments/{j.pk}"))
            if c.shipment__quote_id:
                attrs.append(
                    extra(
                        "成交报价|Accepted quote",
                        c.shipment__quote__number,
                        f"/quotes/{c.shipment__quote_id}",
                    )
                )
        cohort = (
            timezone.localdate(c.created_at)
            if q.by == "created"
            else c.due_on
            if q.by == "due"
            else issued.postings__effective_on
        )
        yield Fact(
            cohort,
            c.number,
            f"/charges/{c.pk}",
            dict(**dimensions(c, j), state=dim(c.state)),
            data,
            attrs,
            c.invoice,
        )


COSTS = Report(
    "costs",
    "费用核销与差异|Charge reconciliation",
    "按费用日期选取非作废记录，展示当前状态。开账与核销按含税额，业务净额扣除已登记税额并排除代收代付。|Select live charges by business date. Current billing and settlements include tax. Net amounts exclude recorded tax and pass-throughs.",
    {"created": "费用登记日|Charge created", "issued": "开账日|Issued", "due": "到期日|Due"},
    (*COST_DIMS, "state"),
    (
        count("charges", "费用数|Charges"),
        amount("estimated_AR", "预估应收|Unbilled AR"),
        amount("billed_AR", "已开应收|Billed AR"),
        amount("settled_AR", "应收已核销|Settled AR"),
        amount("unpaid_AR", "应收未核销|Open AR"),
        amount("overdue_AR", "应收逾期|Overdue AR"),
        amount("estimated_AP", "预估应付|Unbilled AP"),
        amount("accrued", "其中已预提|Of which accrued"),
        amount("billed_AP", "已开应付|Billed AP"),
        amount("settled_AP", "应付已核销|Settled AP"),
        amount("unpaid_AP", "应付未核销|Open AP"),
        amount("overdue_AP", "应付逾期|Overdue AP"),
        amount(
            "estimate",
            "开账前预估|Pre-bill estimate",
            "限留有原预估的已开费用行。|For billed rows with an original estimate.",
            True,
        ),
        amount(
            "variance",
            "开账差额|Bill variance",
            "当前有效含税账单额减该行开账前预估。|Current billed gross less the original estimate on the same line.",
            True,
        ),
        amount("ar_tax", "应收税额|AR tax"),
        amount("ap_tax", "应付税额|AP tax"),
        amount("net_sale", "业务净收入|Net sales"),
        amount("net_cost", "业务净成本|Net costs"),
        amount("pass_amount", "代收代付|Pass-throughs"),
    ),
    cost_rows,
    "party",
    "unpaid_AR",
    commercial=True,
    financial=True,
)


def quotes(quote, money, attrs):
    if not quote:
        return None
    both = [ZERO, ZERO]
    included = False
    attrs.append(extra("成交报价|Accepted quote", quote.number, f"/quotes/{quote.pk}"))
    for row in pricing.entries(quote):
        code = row["currency"]
        if not money.includes(code):
            continue
        included = True
        for i, k in enumerate(("sell", "buy")):
            both[i] += money.amount(row[k], code)
        attrs.append(
            extra(
                "报价售价 / 买价|Quoted sell / buy",
                f"{row['item']} · {tagged(code, row['sell'])} / {tagged(code, row['buy'])}",
            )
        )
    return both if included else None


MIXED = "跨币种缺指定折算表|Mixed currencies without a rate sheet"
UNBILLED = "费用尚未全部开账|Unbilled charges"
UNPAIRED = "缺有效收入或成本|Missing effective revenue or cost"


def job_values(charges, quoted, money, attrs=None, *, mixed=False):
    v = defaultdict(lambda: ZERO)
    sides = set()
    pending = False
    for c, tax in charges:
        sides.add(c.direction)
        pending |= c.state == "estimated"
        gross, vat, details = split(c, tax, money)
        if attrs is not None:
            attrs.extend(details)
        net = gross - vat
        k = "revenue" if c.direction == "AR" else "cost"
        v[k] += net
        if c.state == "estimated":
            v["estimated_" + k] += net
            if c.accrued:
                v["accrued"] += net
        else:
            v["billed_" + k] += net
            if c.bill_id and c.direction == "AP":
                initial = money.amount(c.estimate, c.currency)
                v["ap_baseline"] += initial
                v["ap_delta"] += net - initial
    v["profit"] = v["revenue"] - v["cost"]
    v["billed_profit"] = v["billed_revenue"] - v["billed_cost"]
    # The billed subtotal can contain only one side. The actual cohort must
    # use the same complete revenue/cost pairs as the business explorer.
    reason = ""
    if mixed:
        reason = MIXED
    elif pending:
        reason = UNBILLED
    elif len(sides) != 2 or v["billed_revenue"] <= ZERO:
        reason = UNPAIRED
    v["actual_reason"] = reason
    v["actual_jobs"] = int(not reason)
    v["incomplete_jobs"] = int(bool(reason))
    if not reason:
        v["actual_profit"] = v["billed_profit"]
        v["actual_margin_pct"] = v["billed_profit"]
    elif attrs is not None:
        attrs.append(extra("实际毛利待核|Actual profit unavailable", reason))
    v["estimated_profit"] = v["estimated_revenue"] - v["estimated_cost"]
    v["margin_pct"] = v["profit"]
    v["negative"] = int(v["profit"] < 0)
    for k in ("estimated_revenue", "estimated_cost", "accrued"):
        v.setdefault(k, ZERO)
    if quoted:
        sell, buy = quoted
        v.update(
            quoted_sell=sell,
            quoted_buy=buy,
            quoted_profit=sell - buy,
            revenue_delta=v["revenue"] - sell,
            cost_delta=v["cost"] - buy,
            profit_delta=v["profit"] - (sell - buy),
        )
    return dict(v)


def results(ws, q):
    for batch in jobs(ws, q):
        ids = [j.pk for j in batch]
        quote_ids = [j.quote_id for j in batch if j.quote_id]
        accepted = Quote.objects.filter(workspace=ws).in_bulk(quote_ids)
        charges = defaultdict(list)
        source = charge_set(ws, q).filter(shipment_id__in=ids, pass_through=False)
        for c, tax, _ in billed_lines(source):
            charges[c.shipment_id].append((c, tax))
        # Native reports retain their selected currency, but other active
        # currencies prevent that slice from becoming a whole-job actual.
        mixed = set()
        if not q.money.sheet:
            mixed = set(
                Charge.objects.filter(
                    workspace=ws,
                    shipment_id__in=charges,
                    pass_through=False,
                    opening_balance__isnull=True,
                )
                .exclude(state="void")
                .exclude(currency=q.money.target)
                .order_by()
                .values_list("shipment_id", flat=True)
                .distinct()
            )
        for j in batch:
            attrs = job_links(j)
            quote = accepted[j.quote_id] if j.quote_id else None
            quoted = quotes(quote, q.money, attrs)
            if not quoted and not charges[j.pk]:
                continue
            v = job_values(charges[j.pk], quoted, q.money, attrs, mixed=j.pk in mixed)
            yield Fact(
                day(j, q.by),
                j.number,
                f"/shipments/{j.pk}",
                {"job": dim(j.pk, j.number), **shipment_dims(j)},
                v,
                attrs,
                " · ".join(filter(None, [j.hbl, j.reference, quote.number if quote else ""])),
            )


PROFIT = Report(
    "profit",
    "业务毛利|Job profitability",
    "按单票业务日期选取有报价或费用的未取消业务。当前有效收入减成本，含预估，扣除已登记税额，不含代收代付。报价差额只比较有对应报价的业务。|Select live jobs by shipment dates. Projected results include estimates, less recorded tax, excluding pass-throughs. Compare only jobs with a matching quote.",
    DATES,
    ("job", *JOBS),
    (
        amount("profit", "预计业务毛利|Projected gross profit"),
        Measure(
            "margin_pct",
            "业务毛利率|Gross margin",
            "%",
            mode="ratio",
            places=2,
            base="revenue",
            note="合计业务毛利 ÷ 合计净收入，净收入为零时不计算。|Total gross profit over total net revenue, undefined at zero revenue.",
        ),
        amount("revenue", "预计净收入|Projected net revenue"),
        amount("cost", "预计净成本|Projected net cost"),
        amount(
            "billed_profit",
            "已开账毛利|Billed gross profit",
            "仅计算当前有效已开应收与应付的未税差额。|Net of tax on effective billed lines only.",
        ),
        amount("billed_revenue", "已开净收入|Billed net sales"),
        amount("billed_cost", "已开净成本|Billed net cost"),
        amount("estimated_revenue", "待开净收入|Unbilled revenue"),
        amount("estimated_cost", "待开净成本|Unbilled costs"),
        amount(
            "estimated_profit",
            "待开账毛利|Unbilled profit",
            "待开净收入减待开净成本，单票尚未开齐时可为负。|Unbilled net revenue less unbilled net costs. Can be negative during billing.",
        ),
        amount(
            "accrued",
            "其中已预提|Of which accrued",
            "已包含在待开净成本内。|Included in unbilled costs.",
        ),
        amount("quoted_sell", "报价售价|Quoted sales", observed=True),
        amount("quoted_buy", "报价买价|Quoted buy", observed=True),
        amount("quoted_profit", "报价毛利|Quoted gross profit", observed=True),
        amount("revenue_delta", "收入较报价|Revenue vs quote", observed=True),
        amount("cost_delta", "成本较报价|Cost vs quote", observed=True),
        amount("profit_delta", "毛利较报价|Profit vs quote", observed=True),
        amount(
            "ap_baseline",
            "开应付前预估|AP before billing",
            "限已开应付且留有原费用预估的行。|Only billed AP lines retaining an estimate.",
            True,
        ),
        amount(
            "ap_delta",
            "应付净额较预估|Net AP vs estimate",
            "已开应付未税额减对应行开账前预估。|Billed AP less tax and the corresponding pre-bill estimate.",
            True,
        ),
        amount(
            "actual_profit",
            "实际业务毛利|Actual gross profit",
            "仅限应收应付已开齐且未税收入为正的单票。跨币种须使用指定汇率表。|Fully billed jobs with both sides and positive net revenue. Mixed currencies require an approved rate sheet.",
            observed=True,
        ),
        Measure(
            "actual_margin_pct",
            "实际毛利率|Actual gross margin",
            "%",
            mode="ratio",
            places=2,
            base="billed_revenue",
            note="实际业务毛利合计 ÷ 对应票的已开未税收入合计。|Actual profit over net billed revenue from the same eligible jobs.",
        ),
        Measure("actual_jobs", "可核实毛利票数|Jobs with actual profit"),
        Measure("incomplete_jobs", "实际毛利待核票数|Jobs awaiting actual profit"),
        count("jobs", "业务票数|Jobs"),
        Measure("negative", "亏损票数|Loss-making jobs"),
    ),
    results,
    "customer",
    commercial=True,
    financial=True,
)

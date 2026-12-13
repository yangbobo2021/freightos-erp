# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reconcile projected job results to live, effective charges and signed tax changes."""

from collections import defaultdict
from decimal import Decimal

from django.db.models import Prefetch, Subquery
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .. import pricing
from ..billing.models import AccountEntry, BillLine, CostAccrual
from ..ledger import received
from ..localization import message as localized
from ..models import Charge, Quote, Stage
from ..money import formatted
from ..report_read import consistent_read
from .definitions import JOBS, Fact, Measure, Report, count, dim, extra, job_dimensions
from .jobs import DATES, day, job_links, jobs
from .jobs import dimensions as shipment_dims
from .valuation import UNIT

ZERO = Decimal(0)
COST_DIMS = ("party", "side", "item", "currency", "pass_through", "job", *JOBS)


def amount(key, title, note="", observed=False):
    return Measure(key, title, UNIT, mode="observed" if observed else "sum", note=note)


def tagged(code, x):
    return code + " " + formatted(x, code)


def dimensions(c):
    j = c.shipment
    if j:
        dims = job_dimensions(j)
    else:
        dims = {k: dim(None) for k in JOBS}
        dims["customer"] = dim(c.service_customer_id, c.service_customer.name)
    return dict(
        **dims,
        job=dim(c.shipment_id, j.number if j else None),
        party=dim(c.party),
        side=dim(c.direction),
        item=dim(c.item),
        currency=dim(c.currency),
        pass_through=dim("yes" if c.pass_through else "no"),
    )


def charge_set(ws, q):
    rows = Charge.objects.filter(workspace=ws).exclude(state="void")
    if not q.money.sheet:
        rows = rows.filter(currency=q.money.target)
    return rows.prefetch_related(
        Prefetch(
            "bill_lines",
            BillLine.objects.filter(reserved=True).select_related("bill"),
            to_attr="billed",
        ),
        Prefetch("postings", AccountEntry.objects.order_by("effective_on", "pk"), to_attr="events"),
        Prefetch("accruals", CostAccrual.objects.filter(state="open"), to_attr="accrued"),
    )


def tax_amount(c):
    tax = sum((e.tax_delta for e in c.events), ZERO)
    if tax < 0 or tax > c.amount:
        raise ValidationError(localized("请核对费用的税额 {0}", c.number))
    return tax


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
        fees = fees.filter(shipment__created_at__date__range=(today.replace(day=1), today))
    fees = fees.prefetch_related(
        Prefetch("postings", AccountEntry.objects.only("charge", "tax_delta"), to_attr="events")
    )
    result = defaultdict(lambda: {"AR": ZERO, "AP": ZERO})
    for c in fees.iterator(chunk_size=300):
        result[c.currency][c.direction] += c.amount - tax_amount(c)
    return {
        code: dict(
            revenue=formatted(both["AR"], code),
            cost=formatted(both["AP"], code),
            profit=formatted(both["AR"] - both["AP"], code),
        )
        for code, both in sorted(result.items())
    }


def split(c, money):
    tax = tax_amount(c)
    gross = money.amount(c.amount, c.currency)
    vat = money.amount(tax, c.currency)
    line = c.billed[0] if c.billed else None
    attrs = [
        extra(
            "费用|Charge",
            f"{c.number} · {c.item} · {c.direction} · {tagged(c.currency, c.amount)}",
            f"/charges/{c.pk}",
        )
    ]
    if line:
        attrs.append(extra("关联账单|Related bill", line.bill.reference, f"/bills/{line.bill_id}"))
    elif c.invoice:
        attrs.append(extra("账单号|Invoice", c.invoice))
    if c.accrued:
        attrs.append(extra("预提|Accrual", c.accrued[0].number, "/accruals"))
    if tax:
        attrs.append(extra("其中税额|Included tax", tagged(c.currency, tax)))
    if money.sheet or tax:
        attrs.append(extra("折算净额|Net in report currency", tagged(money.target, gross - vat)))
    return gross, vat, line, attrs


def cost_rows(ws, q):
    fees = (
        charge_set(ws, q)
        .select_related(
            "service_customer", "shipment__owner__user", "shipment__consol", "shipment__quote"
        )
        .prefetch_related("payments")
    )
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
    for c in fees.order_by("-pk").iterator(chunk_size=300):
        j = c.shipment
        gross, vat, line, attrs = split(c, q.money)
        billed = c.state != "estimated"
        paid = q.money.amount(received(c), c.currency)
        unpaid = gross - paid if billed else ZERO
        late = unpaid if c.due_on and c.due_on < q.today else ZERO
        if unpaid < 0 or (billed and not c.due_on):
            raise ValidationError(localized("请核对到期日和收付记录 {0}", c.number))
        estimate = q.money.amount(line.estimate, c.currency) if billed and line else None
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
        issued = next((e for e in c.events if e.event == "invoice"), None)
        if issued:
            attrs.append(
                extra(
                    "推定开账日|Inferred issue" if issued.inferred else "开账日|Issued",
                    issued.effective_on,
                )
            )
        if c.due_on:
            attrs.append(extra("到期日|Due", c.due_on))
        if j:
            attrs.append(extra("单票|Shipment", j.number, f"/shipments/{j.pk}"))
            if j.quote_id:
                attrs.append(
                    extra("成交报价|Accepted quote", j.quote.number, f"/quotes/{j.quote_id}")
                )
        cohort = (
            timezone.localdate(c.created_at)
            if q.by == "created"
            else c.due_on
            if q.by == "due"
            else issued.effective_on
        )
        yield Fact(
            cohort,
            c.number,
            f"/charges/{c.pk}",
            dict(**dimensions(c), state=dim(c.state)),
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


def results(ws, q):
    for batch in jobs(ws, q):
        ids = [j.pk for j in batch]
        quote_ids = [j.quote_id for j in batch if j.quote_id]
        accepted = Quote.objects.filter(workspace=ws).in_bulk(quote_ids)
        charges = defaultdict(list)
        source = charge_set(ws, q).filter(shipment_id__in=ids, pass_through=False)
        for c in source.order_by("pk"):
            charges[c.shipment_id].append(c)
        for j in batch:
            attrs = job_links(j)
            quote = accepted[j.quote_id] if j.quote_id else None
            quoted = quotes(quote, q.money, attrs)
            if not quoted and not charges[j.pk]:
                continue
            v = defaultdict(lambda: ZERO)
            for c in charges[j.pk]:
                gross, vat, line, details = split(c, q.money)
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
                    if line and c.direction == "AP":
                        initial = q.money.amount(line.estimate, c.currency)
                        v["ap_baseline"] += initial
                        v["ap_delta"] += net - initial
            v["profit"] = v["revenue"] - v["cost"]
            v["billed_profit"] = v["billed_revenue"] - v["billed_cost"]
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
            yield Fact(
                day(j, q.by),
                j.number,
                f"/shipments/{j.pk}",
                {"job": dim(j.pk, j.number), **shipment_dims(j)},
                dict(v),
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
        count("jobs", "业务票数|Jobs"),
        Measure("negative", "亏损票数|Loss-making jobs"),
    ),
    results,
    "customer",
    commercial=True,
    financial=True,
)

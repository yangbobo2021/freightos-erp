# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One observation per freight journal voucher, at its actual effective date.

A receipt can settle several open charges. Only the allocated cash lines of
those vouchers count, never the header amount a second time. Offsets affect
settlement, not cash. Open balances remain the separate aging report.
"""

from datetime import date, timedelta
from decimal import Decimal
from heapq import merge
from operator import itemgetter

from ..access import FINANCE
from ..billing import journal
from ..billing.models import FreightBill
from ..billing.statements import EVENTS
from ..models import Charge, Role, Shipment
from ..money import formatted
from .definitions import JOBS, Fact, Measure, Report, count, dim, distinct, extra
from .jobs import JobRef, dimensions
from .profit import amount
from .query import chunks

CALCULATION = (
    "按凭证生效日统计，含税与代收代付。核销含预款抵扣并减冲回。"
    "异币收付按账单币种核销、银行币种计资金。资金含预收预付、退回和收付冲回，不重复计算抵扣。期初迁入及转回仅改变未结余额。单票属性取当前记录。"
    "|By effective voucher date, including tax and pass-throughs. Settlements include advance "
    "applications less reversals. Use the bill currency for settlements and the bank currency for cash. "
    "Cash includes advances, refunds and reversals, never offsets. "
    "Opening imports and returns affect outstanding balances only. "
    "Shipment attributes reflect current records."
)
DIMS = ("event", "party", "side", "item", "currency", "pass_through", "job", *JOBS)
BILL = {"invoice", "credit", "void"}
RECEIPT = {"payment", "offset", "fx_payment"}
UNDONE = {"reversal", "restore", "fx_reversal"}
ZERO = Decimal(0)


def movement(v, money):
    lines = {row["account"]: Decimal(row["debit"]) - Decimal(row["credit"]) for row in v["lines"]}
    event, code, side = v["event"], v["currency"], v["direction"]
    sign = 1 if side == "AR" else -1
    balance = sign * lines.get("receivable" if side == "AR" else "payable", ZERO)
    shift = money.amount(balance, code)
    cash = money.amount(lines.get("cash", ZERO), code)
    values = {"inferred": int(v["inferred"])}
    if event in {"opening", "opening_return"}:
        values["carried_" + side] = shift
    if event in BILL:
        tax = -sign * lines.get("sales_tax" if side == "AR" else "cost_tax", ZERO)
        values["billed_" + side if event == "invoice" else "reduced_" + side] = abs(shift)
        values["net_billed_" + side] = shift
        values["tax_" + side] = money.amount(tax, code)
    if event in RECEIPT | UNDONE:
        values["applied_" + side if event in RECEIPT else "reversed_" + side] = abs(shift)
        values["settled_" + side] = -shift
        if event in {"offset", "restore"}:
            values["offset_" + side] = -shift
    if balance:
        values["change_" + side] = shift
    if "cash" in lines:
        values["inflow" if lines["cash"] > 0 else "outflow"] = abs(cash)
        values["cash"] = cash
        values["cash_" + side] = sign * cash
        if v.get("remittance"):
            values["transfers"] = [v["remittance"]]
    if event in {"advance", "refund"}:
        values["advance_" + side] = sign * cash
    return values, balance or sign * lines["cash"]


def rows(ws, q):
    after = q.previous - timedelta(days=1)
    stream = merge(
        journal.postings(ws, after, q.end),
        journal.deposits(ws, after, q.end),
        key=itemgetter("day", "id"),
    )
    for batch in chunks(v for v in stream if q.money.includes(v["currency"])):
        jobs = {
            j.pk: j
            for j in Shipment.objects.filter(
                workspace=ws, pk__in={v["shipment"] for v in batch if v["shipment"]}
            ).values_list(*JobRef._fields, named=True)
        }
        fees = {
            c.pk: c
            for c in Charge.objects.filter(
                workspace=ws, pk__in={v["charge"] for v in batch if v.get("charge")}
            ).values_list(
                "pk", "pass_through", "service_customer_id", "service_customer__name", named=True
            )
        }
        bills = dict(
            FreightBill.objects.filter(
                workspace=ws, pk__in={v["bill"] for v in batch if v.get("bill")}
            ).values_list("pk", "number")
        )
        for v in batch:
            event = v["event"]
            fee = fees.get(v.get("charge"))
            job = jobs.get(v["shipment"])
            attrs = dimensions(job) if job else {k: dim(None) for k in JOBS}
            if fee and not job:
                attrs["customer"] = dim(fee.service_customer_id, fee.service_customer__name)
            attrs.update(
                party=dim(v["party"]),
                side=dim(v["direction"]),
                item=dim(v.get("item")),
                currency=dim(v["currency"]),
                job=dim(v["shipment"], v["job"]),
                event=dim(event, "|".join(EVENTS[event])),
                pass_through=dim(("yes" if fee.pass_through else "no") if fee else None),
            )
            values, native = movement(v, q.money)
            details = [
                extra("凭证|Voucher", v["id"]),
                extra(
                    "原币绝对金额|Absolute source amount",
                    v["currency"] + " " + formatted(abs(native), v["currency"]),
                ),
                extra("原始参考|Reference", v["reference"]),
            ]
            if v["inferred"]:
                details.append(extra("推定日期，请核对原件|Inferred date, verify source", v["day"]))
            links = []
            for k, title, name, path in (
                ("remittance", "收付流水|Remittance", v.get("transfer"), "remittances"),
                ("charge", "费用|Charge", v.get("number"), "charges"),
                ("bill", "账单记录|Bill record", bills.get(v.get("bill")), "bills"),
                ("funds", "资金申请|Funding request", v.get("funds"), "funds"),
                ("shipment", "单票|Shipment", v["job"], "shipments"),
            ):
                if v.get(k):
                    links.append(f"/{path}/{v[k]}")
                    details.append(extra(title, name, links[-1]))
            reference = " · ".join(
                dict.fromkeys(
                    str(s)
                    for s in (
                        v.get("transfer"),
                        bills.get(v.get("bill")),
                        v["number"],
                        v["reference"],
                        v["job"],
                        v["party"],
                    )
                    if s
                )
            )
            yield Fact(
                date.fromisoformat(v["day"]), v["id"], links[0], attrs, values, details, reference
            )


COLUMNS = (
    ("billed", "开立原额", "Gross issued"),
    ("reduced", "冲减及作废", "Credits and voids"),
    ("net_billed", "开账净变动", "Issued less credits and voids"),
    ("tax", "单列税额变动", "Tax movement"),
    ("applied", "核销原额", "Gross applied"),
    ("reversed", "核销冲回", "Reversals"),
    ("settled", "净核销", "Net applied"),
    ("offset", "其中预款净抵扣", "Of which advance offsets"),
    ("carried", "期初迁入净额", "Net carried in"),
    ("change", "未结变动", "Change in open amount"),
)

POSTINGS = Report(
    "postings",
    "账款发生与收付|Billing and settlement activity",
    CALCULATION,
    {"effective": "凭证生效日|Voucher date"},
    DIMS,
    (
        amount("inflow", "资金流入|Cash in"),
        amount("outflow", "资金流出|Cash out"),
        amount("cash", "净资金流入|Net cash flow"),
        amount("cash_AR", "客户净收款|Net customer receipts"),
        amount("cash_AP", "供应商净付款|Net supplier payments"),
        amount("advance_AR", "预收减退回|Customer advances less refunds"),
        amount("advance_AP", "预付减退回|Supplier advances less refunds"),
        *(
            amount(f"{key}_{side}", f"{prefix}{zh}|{side} · {en}")
            for side, prefix in (("AR", "应收"), ("AP", "应付"))
            for key, zh, en in COLUMNS
        ),
        count("events", "发生凭证数|Vouchers"),
        distinct(
            "transfers",
            "涉及现金的收付单|Cash remittances",
            "按单号去重，冲回与原收付沿用同一单号，单项核销可能没有收付单。|Distinct references including reversals of the same remittance. Direct receipts can lack a remittance.",
        ),
        Measure("inferred", "推定日期数|Inferred dates"),
    ),
    rows,
    "party",
    metric="cash",
    financial=True,
    commercial=True,
    roles=(*FINANCE, Role.AUDITOR),
)

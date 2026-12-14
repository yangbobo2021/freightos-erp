# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Rebuild close-of-business balances at aligned endpoints, including voided bills."""

from decimal import Decimal
from itertools import groupby
from operator import attrgetter

from rest_framework.exceptions import ValidationError

from ..ledger import BUCKETS, age_band
from ..localization import message as localized
from ..models import Charge
from .charges import DETAIL, dimensions, job_ref, service_evidence
from .definitions import Fact, Measure, Report, count, dim, extra
from .profit import COST_DIMS, amount, tagged
from .query import spans


def replay(ws, q):
    side = "AR" if q.report.key == "aging" else "AP"
    ends = [end for _, end in spans(q.start, q.end, q.grain)]
    days = [d - q.duration for d in ends] + ends
    source = Charge.objects.filter(
        workspace=ws,
        direction=side,
        postings__workspace=ws,
        postings__effective_on__lte=q.end,
    )
    if not q.money.sheet:
        source = source.filter(currency=q.money.target)
    rows = source.order_by("-pk", "postings__effective_on", "postings__pk").values_list(
        "pk",
        "number",
        "item",
        "direction",
        "currency",
        "shipment_id",
        *DETAIL,
        "postings__effective_on",
        "opening_balance__issued_on",
        "postings__event",
        "postings__delta",
        "postings__inferred",
        "postings__reference",
        named=True,
    )
    for _, group in groupby(rows.iterator(), key=attrgetter("pk")):
        history = list(group)
        c = history[0]
        job = job_ref(c)
        i = 0
        balance = Decimal(0)
        invoice = None
        due = c.due_on
        dims = dimensions(c, job)
        for day in days:
            while i < len(history) and history[i].postings__effective_on <= day:
                e = history[i]
                balance += e.postings__delta
                if e.postings__event in ("invoice", "opening"):
                    invoice = e
                i += 1
            if not balance:
                if i == len(history):
                    break
                continue
            if balance < 0 or not due or not invoice:
                raise ValidationError(
                    localized("存在日期或余额不一致的费用，请先核对 {0}", c.number)
                )
            late = (day - due).days
            band = age_band(late)
            converted = q.money.amount(balance, c.currency)
            values = dict(
                balance=converted,
                overdue=converted if late > 0 else 0,
                inferred=int(invoice.postings__inferred),
                **{k: converted if band == k else 0 for k in BUCKETS},
            )
            attrs = [
                extra(
                    "推定开账日|Inferred issue" if invoice.postings__inferred else "开账日|Issued",
                    c.opening_balance__issued_on or invoice.postings__effective_on,
                ),
                extra("到期日|Due", due),
                extra("逾期天数|Days late", max(0, late)),
                extra("期末原币余额|Closing in original currency", tagged(c.currency, balance)),
            ]
            service_evidence(c, attrs)
            if invoice.postings__event == "opening":
                attrs.append(extra("期初交接日|Opening cutover", invoice.postings__effective_on))
            if c.shipment_id:
                attrs.append(extra("单票|Shipment", job.number, f"/shipments/{c.shipment_id}"))
            yield Fact(
                day,
                c.number,
                f"/charges/{c.pk}",
                dict(**dims, band=dim(band)),
                values,
                attrs,
                invoice.postings__reference,
            )


def aging(key, title):
    return Report(
        key,
        title,
        "账龄按到期日分档，含代收代付。汇总与分组取截止日余额，趋势按各段期末余额。推定开账日需回查原始凭据。|Aging uses due dates including pass-throughs. Totals and groups close on the last day. Trend points are separate closing balances. Verify inferred dates.",
        {"close": "期末业务日|Close of business"},
        ("band", *COST_DIMS),
        (
            amount("balance", "期末未核销|Closing balance"),
            amount("overdue", "逾期合计|Overdue"),
            amount("current", "未逾期|Not overdue"),
            amount("late30", "逾期 1–30 天|1–30 days"),
            amount("late60", "逾期 31–60 天|31–60 days"),
            amount("late90", "逾期 61–90 天|61–90 days"),
            amount("older", "逾期超过 90 天|Over 90 days"),
            Measure("inferred", "推定开账日行数|Lines with inferred dates"),
            count("charges", "未结行数|Open lines"),
        ),
        replay,
        "party",
        commercial=True,
        financial=True,
        snapshot=True,
    )


AGING = aging("aging", "应收账龄|AR aging")
PAYABLE_AGE = aging("payable_age", "应付账龄|AP aging")

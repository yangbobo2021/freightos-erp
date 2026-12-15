# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A shipment's own service and financial results using the report calculations."""

from calendar import monthrange
from collections import defaultdict
from urllib.parse import urlencode

from django.shortcuts import get_object_or_404
from django.utils import timezone

from .. import pricing
from ..access import require
from ..air.timetable import plan_day
from ..boards.base import INTERNAL
from ..charge_sources import origin, with_sources
from ..models import Charge, Quote, Shipment, Stage
from ..money import digits, formatted
from ..opening.dates import opened
from .charges import settled_lines
from .definitions import Totals
from .drivers import bill_sources, explanation
from .jobs import original_plans, service_values, timeline
from .profit import COSTS, PROFIT, ZERO, job_values, quotes, settlement_values
from .valuation import Valuation, measures_for


class Native(Valuation):
    """No exchange sheet or query defaults are involved in a native result."""

    def __init__(self, code):
        self.target = code
        self.places = digits(code)
        self.sheet = None


def report(key, start, end, **scope):
    return "/performance?" + urlencode(
        dict(report=key, by="created", from_on=start, through=end, **scope)
    )


def values(total):
    return {key: stat["value"] for key, stat in total.summary()["measures"].items()}


def charge_periods(days, job, code):
    if not days:
        return []
    # A report accepts at most 366 consecutive days. Never silently drop older charges.
    groups = [days]
    if (max(days) - min(days)).days > 365:
        by_year = defaultdict(list)
        for d in days:
            by_year[d.year].append(d)
        groups = [by_year[k] for k in sorted(by_year, reverse=True)]
    result = []
    for days in groups:
        a, b = min(days), max(days)
        result.append(dict(start=a, end=b, to=report("costs", a, b, currency=code, f_job=job.pk)))
    return result


def currency_result(job, code, lines, quote, held, created, today, bills, mixed):
    valuation = Native(code)
    costs = Totals(measures_for(COSTS, valuation))
    included, days, attention = [], [], []
    gross, taxes, passed = ZERO, ZERO, ZERO
    stopped = dict(AR=ZERO, AP=ZERO)
    for c, tax, issued, paid in lines:
        settlement = settlement_values(c, c.amount, tax, paid, today, valuation)
        costs.add(settlement)
        days.append(timezone.localdate(c.created_at))
        sign = 1 if c.direction == "AR" else -1
        gross += sign * c.amount
        if c.pass_through:
            passed += sign * c.amount
        else:
            taxes += sign * tax
            included.append((c, tax))
        balance = settlement["unpaid_" + c.direction]
        if balance:
            if c.pk in held:
                stopped[c.direction] += balance
            attention.append(
                dict(
                    id=c.pk,
                    number=c.number,
                    item=c.item,
                    party=c.party,
                    side=c.direction,
                    due=c.due_on,
                    late=c.due_on < today,
                    held=c.pk in held,
                    balance=formatted(balance, code),
                    bill=c.bill_id,
                )
            )
    attention.sort(key=lambda r: (not r["held"], r["due"], r["id"]))
    quoted = quotes(quote, valuation, [])
    profit = None
    actual_reason = None
    if quoted or included:
        totals = Totals(measures_for(PROFIT, valuation))
        facts = job_values(included, quoted, valuation, mixed=mixed and bool(included))
        if facts["actual_reason"]:
            actual_reason = facts["actual_reason"].split("|")
        totals.add(facts)
        profit = values(totals)
    return dict(
        costs=values(costs),
        profit=profit,
        actual_reason=actual_reason,
        explanation=explanation(code, quote, included, bills, profit),
        held={k: formatted(v, code) for k, v in stopped.items()},
        bridge=dict(
            gross=formatted(gross, code), tax=formatted(taxes, code), passed=formatted(passed, code)
        ),
        open_count=len(attention),
        outstanding=attention[:6],
        charge_reports=charge_periods(days, job, code),
        profit_report=report(
            "profit",
            created,
            created,
            currency=code,
            f_job=job.pk,
            **(
                {"metric": "actual_profit"}
                if profit and profit["actual_profit"] is not None
                else {}
            ),
        )
        if profit
        else "",
    )


def financial(ws, job, created, today):
    fees = Charge.objects.filter(workspace=ws, shipment_id=job.pk).exclude(state="void")
    quote = get_object_or_404(Quote, workspace=ws, pk=job.quote_id) if job.quote_id else None
    by_currency = defaultdict(list)
    if quote:
        for entry in pricing.entries(quote):
            by_currency.setdefault(entry["currency"], [])
    held = {
        c.pk
        for c in with_sources(fees.filter(state="invoiced"), ws)
        if (origin(c) or {}).get("held")
    }
    for row in settled_lines(ws, fees):
        by_currency[row[0].currency].append(row)
    bills = bill_sources(ws, job) if by_currency else {}
    mixed = sum(any(not row[0].pass_through for row in rows) for rows in by_currency.values()) > 1
    return dict(
        quote=dict(id=quote.pk, number=quote.number) if quote else None,
        currencies={
            code: currency_result(job, code, items, quote, held, created, today, bills, mixed)
            for code, items in sorted(by_currency.items())
        },
    )


def outcome(request, pk, *, financials=True):
    require(request, INTERNAL)
    ws = request.workspace
    fields = [
        "pk",
        "number",
        "stage",
        "version",
        "customer_id",
        "opened",
        "mode",
        "direction",
        "origin",
        "destination",
        "consol_id",
        "consol__number",
        "consol__etd",
        "consol__eta",
        "plan_etd",
        "plan_eta",
    ]
    if request.commercial and financials:
        fields.append("quote_id")
    source = (
        Shipment.objects.filter(workspace=ws)
        .annotate(plan_etd=plan_day("etd"), plan_eta=plan_day("eta"), opened=opened())
        .values_list(*fields, named=True)
    )
    job = get_object_or_404(source, pk=pk)
    day = timezone.localdate()
    created = job.opened
    result = dict(
        number=job.number,
        stage=job.stage,
        version=job.version,
        created=created,
        as_of=timezone.localtime().isoformat(timespec="seconds"),
        day=day,
    )
    if job.stage == Stage.CANCELLED:
        return result
    dates, _ = timeline(ws, [job.pk])
    plans = original_plans(ws, [job])
    status, timing = service_values(job, dates[job.pk], plans[job.pk], day)
    start = created.replace(day=1)
    end = min(day, created.replace(day=monthrange(created.year, created.month)[1]))
    reports = dict(
        lane=report(
            "service",
            start,
            end,
            f_mode=job.mode,
            f_direction=job.direction,
            f_lane=f"{job.origin}-{job.destination}",
            group="carrier",
            metric="eta_hit",
        ),
        customer=report(
            "volume", start, end, f_customer=job.customer_id, group="mode", metric="jobs"
        ),
    )
    if job.consol_id:
        reports["consol"] = report(
            "volume", start, end, f_consol=job.consol_id, group="customer", metric="jobs"
        )
    result.update(service=status, timing=timing, period=dict(start=start, end=end), reports=reports)
    if request.commercial and financials:
        result["financial"] = financial(ws, job, created, day)
    return result

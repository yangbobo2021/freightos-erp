# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One explicit native currency or a reproducible, fixed-rate management comparison."""

from dataclasses import replace
from decimal import Decimal, localcontext

from django.db.models import Count
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..access import FINANCE, require
from ..billing.models import AccountEntry, Conversion, FundsMovement
from ..exchange.models import RateSheet
from ..exchange.service import verify
from ..models import Charge, Role
from ..money import cash, digits

REVIEW = (*FINANCE, Role.AUDITOR)
UNIT = "¤"


def sheet_note(s):
    return dict(
        id=s.pk,
        number=s.number,
        series=s.series,
        edition=s.edition,
        kind=s.kind,
        base=s.base,
        jurisdiction=s.jurisdiction,
        start=str(s.start),
        end=str(s.end),
        units=sorted(s.rates),
    )


def available_units(ws, report, cohort=None):
    if report.key == "contractcost":
        from ..contracts.models import AllocationPlan

        return list(
            AllocationPlan.objects.filter(workspace=ws)
            .order_by("currency")
            .values_list("currency", flat=True)
            .distinct()
        )
    if report.key == "postings":
        # Retain prior issues of since-voided charges and standalone advances.
        fees = (
            AccountEntry.objects.filter(workspace=ws)
            .order_by()
            .values_list("charge__currency", flat=True)
            .distinct()
        )
        advances = (
            FundsMovement.objects.filter(workspace=ws, kind__in=("advance", "refund"))
            .order_by()
            .values_list("remittance__currency", flat=True)
            .distinct()
        )
        bank = (
            Conversion.objects.filter(workspace=ws)
            .order_by()
            .values_list("remittance__currency", flat=True)
            .distinct()
        )
        return sorted(set(fees).union(advances, bank))
    if report.key == "billflow":
        from .billflow import receivables

        codes = receivables(ws)
    else:
        codes = Charge.objects.filter(workspace=ws)
    if report.snapshot:
        codes = codes.filter(direction="AR" if report.key == "aging" else "AP")
    if report.key == "carriercost":
        codes = codes.filter(carrier_prices__state="posted")
    elif not report.snapshot:
        codes = codes.exclude(state="void")
    if report.key == "costs":
        codes = codes.filter(opening_balance__isnull=True)
    if report.key == "profit":
        codes = codes.filter(pass_through=False, shipment__isnull=False)
        if cohort is not None:
            codes = codes.filter(shipment_id__in=cohort)
    return list(
        codes.values("currency")
        .annotate(n=Count("pk"))
        .order_by("-n", "currency")
        .values_list("currency", flat=True)
    )


class Valuation:
    def __init__(self, request, q, params, *, cohort=None):
        ws = request.workspace
        self.may_convert = request.member.role in REVIEW
        self.units = available_units(ws, q.report, cohort)
        self.native_units = tuple(self.units)
        default = (
            ws.base_currency if ws.base_currency in self.units or not self.units else self.units[0]
        )
        self.target = params.get("currency") or default
        self.places = digits(self.target)
        self.units = list(dict.fromkeys([*self.units, ws.base_currency, self.target]))
        self.choices = []
        self.sheet = None
        self.missing = set()
        self.on = serializers.DateField().run_validation(params.get("valuation_on", q.today))
        if self.may_convert:
            tables = (
                RateSheet.objects.filter(
                    workspace=ws,
                    kind__in=("accounting", "planning"),
                    state="active",
                    jurisdiction__in=("", ws.country),
                    start__lte=self.on,
                    end__gte=self.on,
                )
                .exclude(reviewer=None)
                .defer("original", "checks")
                .order_by("-start", "-pk")
            )
            self.choices = [sheet_note(s) for s in tables if s.author_id != s.reviewer_id]
        if raw := params.get("sheet"):
            require(request, REVIEW)
            pk = serializers.IntegerField(min_value=1, max_value=2**63 - 1).run_validation(raw)
            self.sheet = next(
                (s for s in tables if s.pk == pk and s.author_id != s.reviewer_id), None
            )
            if not self.sheet:
                raise ValidationError("该日没有所选的已复核记账或计划汇率表，请切回原币核对。")
            verify(self.sheet, self.on, self.sheet.kind, ws.country)
            if self.target not in self.sheet.rates:
                raise ValidationError("汇率表缺少目标币种，请改选目标币或返回原币。")

    def scope(self):
        return dict(
            currency=self.target,
            valuation_on=str(self.on),
            sheet=str(self.sheet.pk) if self.sheet else "",
        )

    def basis(self):
        s = self.sheet
        if not s:
            return None
        return dict(
            **sheet_note(s),
            version=s.version,
            source=s.source,
            checksum=s.checksum,
            rates=s.rates,
        )

    def metadata(self):
        return dict(
            units=self.units,
            may_convert=self.may_convert,
            choices=self.choices,
            basis=self.basis(),
        )

    def includes(self, code):
        return self.sheet is not None or code == self.target

    def amount(self, value, code):
        if not self.sheet:
            if code != self.target:
                raise ValidationError("请逐币种核对金额。")
            return Decimal(value)
        rates = self.sheet.rates
        if code not in rates:
            # The row may be excluded by a facet. Never use a partial value for a selected row.
            self.missing.add(code)
            return Decimal(0)
        with localcontext() as ctx:
            ctx.prec = 56
            return cash(
                Decimal(value) * Decimal(rates[self.target]) / Decimal(rates[code]), self.target
            )

    def take_missing(self):
        missing, self.missing = self.missing, set()
        return missing


def measures_for(report, money):
    return tuple(
        replace(m, unit=money.target, places=money.places, monetary=True)
        if m.unit == UNIT
        else replace(m, ratio_unit=money.target)
        if m.mode == "ratio"
        else m
        for m in report.measures
    )


def bind(request, q, params):
    if not q.report.financial:
        return q
    money = q.money = Valuation(request, q, params, cohort=q.cohort)
    measures = measures_for(q.report, money)
    q.report = replace(q.report, measures=measures)
    q.metric = next(m for m in measures if m.key == q.metric.key)
    return q

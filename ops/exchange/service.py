# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal, localcontext
from statistics import median

from ..access import record_event, revise
from ..boards.freight import amount_text, ensure
from ..controls.registers import independent
from ..money import cash, distribute, require_amount, rounded
from .models import RateSheet
from .sources import checksum


def verify(sheet, day, kind, jurisdiction=None):
    ensure(
        sheet
        and sheet.kind == kind
        and sheet.state == "active"
        and sheet.start <= day <= sheet.end,
        "没有符合用途及日期的已核定汇率。",
    )
    if jurisdiction:
        ensure(not sheet.jurisdiction or sheet.jurisdiction == jurisdiction, "汇率适用法域不符。")
    if kind == "customs":
        ensure(
            sheet.jurisdiction and jurisdiction == sheet.jurisdiction,
            "请按本次申报法域核对适用汇率。",
        )


def factor(sheet, currency, target):
    ensure(currency in sheet.rates and target in sheet.rates, "汇率表缺少来源或目标币种。")
    with localcontext() as ctx:
        ctx.prec = 56
        return Decimal(sheet.rates[target]) / Decimal(sheet.rates[currency])


def convert(sheet, amount, currency, target, day, kind, jurisdiction=None):
    amount = require_amount(amount, currency, positive=False)
    if currency == target and not sheet:
        return amount
    verify(sheet, day, kind, jurisdiction)
    ensure(currency in sheet.rates and target in sheet.rates, "缺少币种换算依据。")
    with localcontext() as ctx:
        ctx.prec = 56
        result = cash(
            amount * Decimal(sheet.rates[target]) / Decimal(sheet.rates[currency]), target
        )
        return require_amount(result, target, positive=False)


def split(sheet, amounts, currency, target, day, kind, jurisdiction=None):
    values = [require_amount(v, currency, positive=False) for v in amounts]
    ensure(values and all(v >= 0 for v in values), "请提供非负明细金额。")
    total = convert(sheet, sum(values), currency, target, day, kind, jurisdiction)
    return distribute(total, values, target) if sum(values) else [cash(0, target) for _ in values]


def source(sheet):
    if not sheet:
        return None
    return dict(
        number=sheet.number,
        version=sheet.version,
        kind=sheet.kind,
        base=sheet.base,
        jurisdiction=sheet.jurisdiction,
        from_date=str(sheet.start),
        to_date=str(sheet.end),
        edition=sheet.edition,
        series=sheet.series,
        source=sheet.source,
        sha256=sheet.checksum,
        rates=sheet.rates,
    )


def compare(sheet):
    history = list(
        RateSheet.objects.filter(
            workspace_id=sheet.workspace_id,
            series=sheet.series,
            kind=sheet.kind,
            base=sheet.base,
            state="active",
            start__lte=sheet.start,
        )
        .exclude(pk=sheet.pk)
        .order_by("-start", "-pk")[:12]
    )
    prior = history[0] if history else None
    rows = []
    for code, raw in sorted(sheet.rates.items()):
        if code == sheet.base:
            continue
        series = [Decimal(h.rates[code]) for h in history if code in h.rates]
        if not series:
            continue
        v = Decimal(raw)
        central = median(series)
        deviation = median([abs(x - central) for x in series])
        distance = abs(v - central)
        delta = (v / series[0] - 1) * 100
        # A large move or an outlier relative to the median absolute deviation prompts review.
        far = distance > central * Decimal("0.15") or (
            len(series) >= 4 and distance > max(6 * deviation, central * Decimal("0.03"))
        )
        inverse = far and abs(v * series[0] - 1) < Decimal("0.04")
        rows.append(
            dict(
                currency=code,
                last=amount_text(series[0]),
                median=amount_text(central),
                samples=len(series),
                percent=amount_text(rounded(delta, 3)),
                alert="inverse" if inverse else "shift" if far else "",
            )
        )
    return dict(number=prior.number if prior else "", history=[h.pk for h in history], rows=rows)


def stage(board, d):
    ensure(d["start"] <= d["end"], "适用日期倒置。")
    if d["kind"] == "customs":
        ensure(d["jurisdiction"], "请指定关务汇率适用法域。")
    series = RateSheet.objects.filter(workspace=board.ws, series=d["series"])
    ensure(
        not series.exclude(
            kind=d["kind"], base=d["base"], jurisdiction=d["jurisdiction"], format=d["format"]
        ).exists(),
        "同系列的用途、基准、法域及来源格式须一致。",
    )
    ensure(not series.filter(edition=d["edition"]).exists(), "已登记本版。")
    sheet = board.add(
        RateSheet, "FX", checksum=checksum(d["original"]), author=board.req.member, **d
    )
    sheet.checks = compare(sheet)
    sheet.save(update_fields=["checks"])
    return sheet


def approve(board, s, d):
    independent(board, s)
    ok = d["decision"] == "accept"
    if ok:
        ensure(checksum(s.original) == s.checksum, "请核实汇率原件。")
        report = compare(s)
        ensure(report == s.checks, "适用期间已有其他版本审批，请退回并重新比较。")
        if any(x["alert"] for x in report["rows"]):
            ensure(d["outliers"], "请确认已对照原始公布值核实异常及计价方向。")
        overlap = RateSheet.objects.filter(
            workspace=board.ws, series=s.series, state="active", start__lte=s.end, end__gte=s.start
        )
        for prior in overlap:
            ensure(
                s.start == prior.start and s.end == prior.end and prior.pk < s.pk and d["replace"],
                "同系列日期重叠，仅可换版相同区间或撤回重报。",
            )
            revise(prior, state="superseded", reason=s.number + " · " + d["evidence"][:264])
            record_event(board.req, prior, "supersede", replacement=s.number)
    revise(
        s, state="active" if ok else "rejected", reviewer=board.req.member, decision=d["evidence"]
    )

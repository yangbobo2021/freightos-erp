# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Match energy purchases to original odometer reports without consuming a reading twice."""

from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from statistics import median

from django.db.models import OuterRef, Q, Subquery
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..boards import sheets
from ..boards.forms import choice, code, instant, validate
from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, ensure, money, qty
from ..money import formatted, require_amount, rounded
from ..pairing import assign
from . import common as c
from . import intake, reading
from .models import EnergyMatch, EnergyStatement, EnergyTicket, RoadReading

BOARD = "fleet-energy"
VACANT = ("void", "rejected")
FIELDS = [
    code("reference", "交易号|Transaction", 100),
    code("asset", "设备代码|Asset code", 36),
    instant("at", "交易时间|Transaction time"),
    choice("fuel", "能源|Energy", c.ENERGY),
    qty("quantity", "用量|Quantity"),
    money("amount", "金额|Amount"),
    code("meter", "读数编号|Reading ID", 20, False),
]
HEAD = {reading.fold(v): f.key for f in FIELDS for v in (f.key, *f.label.split("|"))}
FUELS = reading.choices(c.ENERGY)
LIMIT = 500


def parse(board, source):
    checksum, header, rows = sheets.read(source, limit=LIMIT, width=len(FIELDS))
    names = [HEAD.get(reading.fold(x)) for x in header]
    ensure(
        all(names)
        and len(set(names)) == len(names)
        and all(f.key in names for f in FIELDS if f.required),
        "请使用指定表头，各列不能重复。",
    )
    result = []
    for n, line in rows:
        ensure(len(line) <= len(names), f"第 {n} 行超出表头。")
        data = dict(zip(names, line, strict=False))
        key = reading.fold(data.get("fuel", ""))
        data["fuel"] = FUELS.get(key, key)
        try:
            fields = validate(FIELDS, board.req, None, data)
        except ValidationError as exc:
            raise ValidationError(f"第 {n} 行 · " + sheets.message(exc.detail)) from exc
        result.append(dict(row=n, **intake.references(fields)))
    return checksum, result


def energy_rows(fleet, at, until, assets, existing):
    """Include an initial odometer if there is no earlier entry for this energy type."""
    prior = (
        RoadReading.objects.filter(asset_id=OuterRef("asset_id"))
        .filter(
            Q(at__lt=OuterRef("at")) | Q(at=OuterRef("at"), pk__lt=OuterRef("pk")),
            Q(fuel=OuterRef("fuel")) | Q(source="initial"),
        )
        .order_by("-at", "-pk")
    )
    used = EnergyMatch.objects.filter(active=True, reading__asset__fleet=fleet)
    if existing:
        used = used.exclude(statement=existing)
    return (
        RoadReading.objects.filter(
            asset__fleet=fleet, asset__code__in=assets, at__range=(at, until), energy__gt=0
        )
        .exclude(pk__in=used.values("reading_id"))
        .annotate(previous=Subquery(prior.values("km")[:1]))
        .select_related("asset")
        .order_by("at", "id")
    )


def benchmarks(fleet, groups, currency, until):
    historic = {}
    for fuel in sorted({key[1] for key in groups}):
        q = EnergyMatch.objects.filter(
            active=True,
            statement__state="issued",
            statement__fleet=fleet,
            currency=currency,
            reading__fuel=fuel,
            at__lt=until,
        ).order_by("-at", "-pk")
        prices = list(q.values_list("amount", "quantity", "statement__number")[:80])
        historic[fuel] = dict(size=len(prices))
        if len(prices) >= 5:
            paid = [v / qty for v, qty, _ in prices]
            mid = median(paid)
            mad = median(abs(v - mid) for v in paid)
            historic[fuel].update(
                median=num(mid), mad=num(mad), sources=sorted({n for _, _, n in prices})
            )
    return historic


def split(d, rows, existing):
    fleet, vendor = d["fleet"], d["vendor"]
    code = d["currency"]
    ensure(vendor.active and fleet.kind == "own", "请选择有效供应商和自营车队。")
    ensure(
        d["start"] <= d["end"] <= c.local(fleet) and (d["end"] - d["start"]).days <= 365,
        "请核对车队当地账期，至多 366 天。",
    )
    bills = EnergyStatement.objects.filter(vendor=vendor, invoice=d["invoice"]).exclude(
        state__in=VACANT
    )
    tickets = EnergyTicket.objects.filter(active=True, vendor=vendor)
    if existing:
        bills = bills.exclude(pk=existing.pk)
        tickets = tickets.exclude(match__statement=existing)
    ensure(not bills.exists(), "该供应商账单已登记。")
    grouped = defaultdict(lambda: defaultdict(list))
    times = []
    names = set()
    traces = {}
    sum_value = Decimal(0)
    for x in rows:
        prefix = f"第 {x['row']} 行 · "
        ensure(x["reference"] not in names, prefix + "交易号重复。")
        names.add(x["reference"])
        ensure(x["fuel"] != "other", prefix + "请指定带计量单位的能源种类。")
        at = datetime.fromisoformat(x["at"])
        times.append(at)
        ensure(
            at <= timezone.now() and d["start"] <= c.local(fleet, at) <= d["end"],
            prefix + "交易时间超出账期或晚于当前时刻。",
        )
        sum_value += require_amount(x["amount"], code)
        meter = x["meter"]
        asset = (x["asset"], x["fuel"])
        if meter:
            ensure(
                traces.setdefault(meter, asset) == asset, prefix + "同一读数的车辆及能源须一致。"
            )
        grouped[asset][meter or x["row"]].append(x)
    ensure(require_amount(d["amount"], code) == sum_value, "逐笔金额合计与账单不符。")
    ensure(not tickets.filter(reference__in=names).exists(), "该供应商已有同号交易占用。")
    return grouped, min(times), max(times)


def compact(items):
    return dict(
        rows=[x["row"] for x in items],
        refs=[x["reference"] for x in items],
        quantity=num(sum(Decimal(x["quantity"]) for x in items)),
        amount=num(sum(Decimal(x["amount"]) for x in items)),
        meter=items[0]["meter"],
        asset=items[0]["asset"],
        fuel=items[0]["fuel"],
    )


def costs(data, groups, meters, hours, tolerance):
    match = []
    max_seconds = hours * 3600
    for row, transactions in zip(data, groups, strict=True):
        qty = Decimal(row["quantity"])
        times = [datetime.fromisoformat(r["at"]) for r in transactions]
        edges = {}
        for pk, rec in meters.items():
            if row["meter"] and row["meter"] != "R" + str(pk):
                continue
            delta = abs(rec.energy - qty)
            if 100 * delta > tolerance * rec.energy:
                continue
            gaps = [abs((t - rec.at).total_seconds()) for t in times]
            if max(gaps) > max_seconds:
                continue
            # One thousandth of a unit outranks the combined time slack
            # of the largest statement (500 rows times 72 hours).
            edges[pk] = int(delta * 1000) * 1_000_000_000 + sum(int(x) for x in gaps)
        row["candidates"] = ["R" + str(pk) for pk in list(edges)[:12]]
        row["count"] = len(edges)
        match.append(edges)
    return match


def accepted(line, r, hist, items):
    km = r.km - r.previous if r.previous is not None else None
    ensure(km is not None and km >= 0, "缺少连续里程依据。")
    price = Decimal(line["amount"]) / Decimal(line["quantity"])
    warnings = []
    if r.energy != Decimal(line["quantity"]):
        warnings.append("用量有差异")
    if "median" in hist:
        mid = Decimal(hist["median"])
        if abs(price - mid) > max(4 * Decimal(hist["mad"]), mid * Decimal("0.20")):
            warnings.append("单位价格偏离历史")
    if not km:
        warnings.append("区间无新增里程")
    line.update(
        reading=r.pk,
        version=r.version,
        observed=r.at.isoformat(),
        odometer=num(r.km),
        actual=num(r.energy),
        km=num(km),
        deviation=num(Decimal(line["quantity"]) - r.energy),
        per_hundred=num(rounded(r.energy * 100 / km, 4)) if km else "",
        cost_km=num(rounded(Decimal(line["amount"]) / km, 6)) if km else "",
        unit=num(rounded(price, 6)),
        warnings=warnings,
        seconds=max(
            int(abs((r.at - datetime.fromisoformat(x["at"])).total_seconds())) for x in items
        ),
    )


def calculate(board, d, existing=None):
    if existing:
        checksum, rows = existing.facts["checksum"], existing.facts["rows"]
    else:
        checksum, rows = parse(board, d["data"])
    grouped, first, last = split(d, rows, existing)
    history = (
        existing.facts["history"]
        if existing
        else benchmarks(d["fleet"], grouped, d["currency"], first)
    )
    window = timedelta(hours=d["hours"])
    selected = energy_rows(
        d["fleet"], first - window, last + window, {key[0] for key in grouped}, existing
    )
    meters = defaultdict(dict)
    for n, r in enumerate(selected.iterator()):
        ensure(n < 25000, "候选超过 25000 条，请缩短账期。")
        meters[(r.asset.code, r.fuel)][r.pk] = r
    matched = []
    needs_review = False
    errors = []
    for scope, block in grouped.items():
        lines = [compact(items) for items in block.values()]
        candidates = meters[scope]
        matrix = costs(lines, block.values(), candidates, d["hours"], d["tolerance"])
        ensure(sum(map(len, matrix)) <= 25000, "候选组合过多，请缩短匹配时差或指定读数。")
        result = assign(matrix)
        for i, line in enumerate(lines):
            if not result or i in result.ambiguous:
                problem = (
                    "找不到候选"
                    if not line["count"]
                    else "组内无法一一匹配"
                    if not result
                    else "同优组合，请填读数编号"
                )
                line["error"] = problem
                errors.append(f"{scope[0]} · {line['rows'][0]} · {problem}")
            else:
                reading = candidates[result.ids[i]]
                accepted(line, reading, history[scope[1]], block[line["meter"] or line["rows"][0]])
                needs_review = bool(line["warnings"]) or needs_review
        matched.extend(lines)
    facts = dict(
        fleet=d["fleet"].code,
        zone=d["fleet"].zone,
        vendor=d["vendor"].name,
        vendor_id=d["vendor"].pk,
        invoice=d["invoice"],
        start=d["start"].isoformat(),
        end=d["end"].isoformat(),
        currency=d["currency"],
        amount=formatted(d["amount"], d["currency"]),
        hours=d["hours"],
        tolerance=num(d["tolerance"]),
        checksum=checksum,
        rows=rows,
        matched=matched,
        history=history,
        needs_review=needs_review,
        errors=errors,
    )
    return facts, canonical_digest(facts)

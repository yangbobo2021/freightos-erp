# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Replay immutable physical movements by site day. Monetary arithmetic is decimal."""

from collections import Counter, defaultdict
from datetime import datetime, time, timedelta
from decimal import ROUND_CEILING, Decimal, localcontext
from itertools import groupby
from zoneinfo import ZoneInfo

from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, ensure
from ..fulfilment.models import CaseScan, PickScan
from ..money import cash, formatted, require_amount
from ..totals import fixed_totals
from . import common as c
from .models import KitOrder, StockPosition, StockPosting

BILLS = "storage-bills"
RATES = "storage-prices"
ZERO = Decimal(0)
DAY = timedelta(days=1)
STORAGE = ("closing", "peak")
JOBS = ("assemble", "split", "service")
ACTIONS = (
    "receive",
    "inspect",
    "putaway",
    "pick",
    "pack",
    "ship",
    "transfer",
    "move",
    "return",
    "dispose",
    "replenish",
    "cross",
    *JOBS,
)
SERVICES = {
    "closing": "日终仓租|Closing stock",
    "peak": "日峰值仓租|Peak stock",
    "base": "本期固定费|Fixed per statement",
    **{k: c.KINDS[k] for k in ACTIONS},
}
UNITS = {
    "unit": "商品单位|Item units",
    "kg": "公斤|kg",
    "m3": "立方米|m³",
    "lots": "库存批次数|Lots",
    "bins": "占用位|Occupied bins",
    "labels": "非空标签数|Tagged loads",
    "events": "作业次数|Events",
    "refs": "业务单数|References",
    "minutes": "加工人工分钟|Labour minutes",
    "flat": "一次|Once",
}
DISTINCT = {"lots", "bins", "labels", "events", "refs"}


def validate(contract, currency, row):
    service, basis, p = row["service"], row["basis"], row["product"]
    ensure(not p or p.owner_id == contract.owner_id, "限定商品与货主不符。")
    if service == "base":
        ensure(
            basis == "flat"
            and not p
            and row["step"] == 1
            and not row["allowance"]
            and not row["threshold"],
            "固定费按期一次计价。",
        )
    else:
        ensure(basis != "flat", "按期一次只适用于固定费。")
    if service in STORAGE:
        ensure(
            basis not in ("events", "refs", "minutes"),
            "仓租请按商品、重量、体积、批次、库位或标签计费。",
        )
    else:
        ensure(not row["free_days"], "仅仓租可设置免租天数。")
    ensure((row["threshold"] is None) == (row["excess"] is None), "请同时填写分档起点和超出单价。")
    if basis == "minutes":
        ensure(service in JOBS and not p, "工时仅适用于整单加工。")
    require_amount(row["floor"], currency, positive=False)


def rate_facts(r):
    return dict(
        code=r.code,
        service=r.service,
        basis=r.basis,
        product=r.product.sku if r.product_id else "",
        free_days=r.free_days,
        step=num(r.step),
        rate=num(r.rate),
        allowance=num(r.allowance),
        threshold=r.threshold,
        excess=num(r.excess),
        floor=num(r.floor),
    )


def tariff(r, value, currency):
    chargeable = max(ZERO, value - r.allowance)
    steps = (chargeable / r.step).to_integral_value(rounding=ROUND_CEILING)
    first = min(steps, r.threshold) if r.threshold else steps
    fee = first * r.rate + (steps - first) * (r.excess or ZERO)
    return steps, cash(max(r.floor, fee) if chargeable else ZERO, currency)


def day_start(day, house):
    return datetime.combine(day, time.min, ZoneInfo(house.zone))


def opening(contract, start):
    rows = StockPosting.objects.filter(
        position__lot__contract=contract, event__at__lt=day_start(start, contract.warehouse)
    ).exclude(quantity=0)
    return {k: n for k, (n,) in fixed_totals(rows, "position_id", "quantity").items() if n}


def profile(p):
    product = p.lot.product
    return dict(
        number=p.number,
        lot=p.lot.number,
        sku=product.sku,
        day=str(c.today(p.bin.warehouse, p.lot.received)),
        label=p.plate,
        bin=p.bin.code,
        condition=p.condition,
        uom=product.uom,
        weight=num(product.weight),
        volume=num(product.volume),
    )


def movements(contract, start, end, balances):
    warehouse = contract.warehouse
    raw = (
        StockPosting.objects.filter(
            position__lot__contract=contract,
            event__at__gte=day_start(start, warehouse),
            event__at__lt=day_start(end + DAY, warehouse),
        )
        .exclude(quantity=0)
        .order_by("event__at", "event_id", "pk")
    )
    data = list(raw.values_list("event_id", "position_id", "quantity"))
    pos_ids = set(balances) | {v[1] for v in data}
    positions = StockPosition.objects.select_related("lot__product", "bin__warehouse").in_bulk(
        pos_ids
    )
    from .models import StockEvent

    events = StockEvent.objects.in_bulk({x[0] for x in data})
    void = set(
        PickScan.objects.filter(order__contract=contract, reversal__isnull=False).values_list(
            "event_id", flat=True
        )
    )
    void.update(
        CaseScan.objects.filter(
            line__carton__order__contract=contract, voided__isnull=False
        ).values_list("event_id", flat=True)
    )
    minutes = dict(
        KitOrder.objects.filter(
            contract=contract,
            completed__gte=day_start(start, warehouse),
            completed__lt=day_start(end + DAY, warehouse),
        ).values_list("pk", "minutes")
    )
    entries = defaultdict(list)
    sources = []
    for key, group in groupby(data, key=lambda row: row[0]):
        e = events[key]
        ensure(
            e.owner_id == contract.owner_id and e.warehouse_id == contract.warehouse_id,
            "货主流水归属不符。",
        )
        lines = [(positions[p], n) for _, p, n in group]
        labour = minutes.get(e.related, 0) if e.kind in JOBS else 0
        day = c.today(warehouse, e.at)
        entries[day].append((e, lines, key in void, labour))
        sources.append(
            dict(
                id=e.pk,
                number=e.number,
                day=str(day),
                at=e.at.isoformat(),
                kind=e.kind,
                reference=e.reference,
                minutes=labour,
                cancelled=key in void,
                changes=[[p.number, num(q)] for p, q in lines],
            )
        )
    return positions, entries, sources


def measure(p, n, basis):
    product = p.lot.product
    if basis == "unit":
        return n
    if basis == "kg":
        return n * product.weight
    if basis == "m3":
        return n * product.volume
    raise ValueError("Unsupported unit")


def distinct(p, e, basis):
    if basis == "labels":
        return p.plate
    if basis == "bins":
        return p.bin_id
    if basis == "lots":
        return p.lot_id
    if basis == "events":
        return e.pk
    if basis == "refs":
        return (e.source, e.related)
    raise ValueError("Unsupported dimension")


class Meter:
    def __init__(self, rate, day):
        self.rate = rate
        self.day = day
        self.total = ZERO
        self.peak = ZERO
        self.used = Counter()
        self.basis = rate.basis
        self.storage = rate.service in STORAGE
        self.trigger = ""

    def add(self, p, n, e=None):
        r = self.rate
        if r.product_id and r.product_id != p.lot.product_id:
            return
        if self.storage:
            if p.condition == "transit" or p.bin.usage == "transit":
                return
            if (
                r.free_days
                and (self.day - c.today(p.bin.warehouse, p.lot.received)).days < r.free_days
            ):
                return
        if self.basis in DISTINCT:
            key = distinct(p, e, self.basis)
            if key:
                before = self.used[key]
                self.used[key] += n
                self.total += int(self.used[key] > 0) - int(before > 0)
        else:
            self.total += measure(p, n, self.basis)

    def update(self, ref):
        # Only commit a peak after all legs of a move have been applied.
        if self.total > self.peak:
            self.peak = self.total
            self.trigger = ref

    def value(self):
        return self.peak if self.rate.service == "peak" else self.total


def calculate(card, start, end):
    with localcontext() as ctx:
        ctx.prec = 56
        return compute(card, start, end)


def compute(card, start, end):
    cn = card.contract
    house = cn.warehouse
    ensure(
        card.start <= start <= end <= card.end
        and end < c.today(house)
        and (end - start).days < 366,
        "请选择价表生效范围内已结束的 1 至 366 个仓库当地日。",
    )
    rates = list(card.items.select_related("product").order_by("pk"))
    currency = card.currency
    balances = opening(cn, start)
    positions, entries, sources = movements(cn, start, end, balances)
    by_id = {v: profile(positions[v]) for v in sorted(positions)}
    facts = dict(
        tariff=card.number,
        contract=cn.number,
        owner=cn.owner.name,
        warehouse=house.code,
        zone=house.zone,
        start=str(start),
        end=str(end),
        currency=currency,
        minimum=num(card.minimum),
        rates=[rate_facts(x) for x in rates],
        positions=list(by_id.values()),
        opening={positions[k].number: num(n) for k, n in balances.items()},
        events=sources,
    )
    lines = []
    summary = defaultdict(Decimal)
    total = ZERO
    # Reuse meters across day boundaries. Only units reaching the end
    # of their free period need adding in the morning.
    carried = {}
    received = defaultdict(list)
    for key, p in positions.items():
        received[c.today(house, p.lot.received)].append(key)
    day = start
    while day <= end:
        storage = []
        actions = defaultdict(list)
        all_rates = []
        for r in rates:
            if r.service == "base" and day != end:
                continue
            meter = carried.get(r.pk) or Meter(r, day)
            all_rates.append(meter)
            if meter.storage:
                storage.append(meter)
                meter.day = day
                meter.peak = ZERO
                meter.trigger = ""
                if day == start:
                    carried[r.pk] = meter
                    for key, n in balances.items():
                        meter.add(positions[key], n)
                elif r.free_days:
                    for key in received[day - DAY * r.free_days]:
                        if key in balances:
                            meter.add(positions[key], balances[key])
                meter.update("opening")
            elif r.service == "base":
                meter.total = Decimal(1)
            else:
                actions[r.service].append(meter)
        for e, rows, voided, minutes in entries[day]:
            for p, n in rows:
                after = balances.get(p.pk, ZERO) + n
                ensure(after >= 0, "实物流水出现负余额，请先核对。")
                if after:
                    balances[p.pk] = after
                else:
                    balances.pop(p.pk, None)
                for meter in storage:
                    meter.add(p, n, e)
            for meter in storage:
                meter.update(e.number)
            if voided or (e.kind == "return" and e.source != "returns"):
                continue
            for meter in actions[e.kind]:
                if meter.basis == "minutes":
                    meter.total += minutes
                    continue
                sign = -1 if e.kind in ("ship", "dispose", "transfer") else 1
                for p, n in rows:
                    if n * sign > 0:
                        meter.add(p, n * sign, e)
        for meter in all_rates:
            r = meter.rate
            value = meter.value()
            if not value and not meter.storage:
                continue
            steps, fee = tariff(r, value, currency)
            total += fee
            summary[r.code] += fee
            lines.append(
                dict(
                    day=str(day),
                    code=r.code,
                    measure=num(value),
                    steps=num(steps),
                    peak_at=meter.trigger if r.service == "peak" else "",
                    amount=formatted(fee, currency),
                )
            )
        day += DAY
    floor = max(card.minimum - total, ZERO)
    total = require_amount(total + floor, currency, positive=False)
    facts.update(
        lines=lines,
        subtotal={k: formatted(v, currency) for k, v in summary.items()},
        top_up=formatted(floor, currency),
        total=formatted(total, currency),
    )
    return total, canonical_digest(facts), facts

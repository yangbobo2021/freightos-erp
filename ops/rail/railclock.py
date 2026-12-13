# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Rail dwell periods. Wall-clock service days are distinct from elapsed increments."""

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from ..boards.freight import ensure
from ..contracts.calendar import Days
from ..money import cash, formatted, require_amount
from . import common as c
from . import stays

MINUTE = timedelta(minutes=1)
DAY = timedelta(days=1)
ZERO = timedelta()
FLAGS = {
    "free": "免计|Free",
    "debit": "计量|Debit",
    "closed": "非工作日|Closed",
    "skip": "不含首段|Excluded first period",
    "pause": "全段停计|Suspended",
    "short": "未满末期|Incomplete final period",
}


def iso(dt):
    return dt.astimezone(UTC).isoformat()


def pauses(tariff, r):
    result = []
    if tariff.terms["pause"] and r.ordered and r.ordered < r.placed:
        result.append((r.ordered.astimezone(UTC), r.placed.astimezone(UTC), "order-in"))
    for w in r.waivers.filter(tariff=tariff, state="active").order_by("start", "pk"):
        result.append((w.start.astimezone(UTC), w.end.astimezone(UTC), w.number))
    return sorted(result)


def suspended(paused):
    merged = []
    for start, end, _ in paused:
        if merged and merged[-1][1] >= start:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def measure(begin, end, blocked):
    lost = sum(
        (max(ZERO, min(end, b) - max(begin, a)) for a, b in blocked if b > begin and a < end), ZERO
    )
    return max(ZERO, end - begin - lost)


def deadline(begin, needed, blocked):
    for a, b in blocked:
        if b <= begin:
            continue
        if begin + needed < a:
            break
        needed -= max(ZERO, a - begin)
        begin = b
    return begin + needed


def elapsed(t, begin, end, blocked):
    step = t.terms["step"] * MINUTE
    active = measure(begin, end, blocked)
    units, remainder = divmod(active, step)
    if remainder and t.terms["rounding"] == "start":
        units += 1
    due = deadline(begin, t.free * step, blocked)
    return dict(
        free_used=min(t.free, units),
        debits=max(0, units - t.free),
        rows=[],
        active_seconds=str(Decimal(active // timedelta(microseconds=1)) / 1000000),
        exposure=iso(due),
    )


def local_edge(day, cut, zone):
    # Take the first occurrence in a fold. In a gap take the next legal local minute.
    civil = datetime.combine(day, cut)
    for _ in range(1441):
        candidate = civil.replace(tzinfo=zone, fold=0).astimezone(UTC)
        if candidate.astimezone(zone).replace(tzinfo=None) == civil:
            return candidate
        civil += MINUTE
    ensure(False, "本站切日时刻不可用。")


def available_at(start, blocked):
    for a, b in blocked:
        if a <= start < b:
            start = b
    return start


def service_days(t, begin, end, blocked):
    zone = ZoneInfo(t.station.zone)
    cal = Days(t.calendar) if t.calendar_id else None
    day = begin.astimezone(zone).date()
    cut = time.fromisoformat(t.terms["cut"])
    if local_edge(day, cut, zone) > begin:
        day -= DAY
    start = local_edge(day, cut, zone)
    rows = []
    used = debits = 0
    exposure = None
    remaining = t.free
    for _ in range(7301):
        next_day = day + DAY
        stop = local_edge(next_day, cut, zone)
        left = max(start, begin)
        right = min(end, stop)
        active = measure(left, right, blocked) if left < right else ZERO
        if left >= stop:
            status = "skip"
        elif start < begin and t.terms["first"] == "next":
            status = "skip"
        elif (
            cal
            and t.terms["free_days" if remaining else "charge_days"] == "working"
            and not cal.working(day)
        ):
            status = "closed"
        elif not measure(left, stop, blocked):
            status = "pause"
        else:
            before = remaining
            remaining = max(0, remaining - 1)
            if not before and not exposure:
                exposure = available_at(left, blocked)
            if not active:
                status = "pause"
            elif right < stop and t.terms["rounding"] == "full":
                status = "short"
            elif before:
                status = "free"
                used += 1
            else:
                debits += 1
                status = "debit"
        if left < right:
            rows.append(
                dict(
                    day=str(day),
                    start=iso(left),
                    end=iso(right),
                    minutes=active // MINUTE,
                    status=status,
                )
            )
        start = stop
        day = next_day
        if start >= end and exposure:
            break
    ensure(start >= end and exposure, "请核对工作日历和免期，预计起费点超出可核算范围。")
    return dict(
        free_used=used, debits=debits, rows=rows, active_seconds=None, exposure=iso(exposure)
    )


def assess(t, r, end):
    ensure(stays.checksum(r) == r.basis, "送达记录已变化。")
    start = getattr(r, t.trigger)
    ensure(start, "合同要求的起算时刻缺失。")
    begin = start.astimezone(UTC)
    finish = end.astimezone(UTC)
    ensure(begin <= finish and finish - begin <= timedelta(days=3660), "请核实在站试算时间。")
    waiting = pauses(t, r)
    blocked = suspended(waiting)
    process = elapsed if t.method == "elapsed" else service_days
    return dict(
        process(t, begin, finish, blocked),
        start=iso(begin),
        end=iso(finish),
        actual=bool(r.state == "closed" and r.ended == end),
        suspended=[dict(start=iso(a), end=iso(b), source=k) for a, b, k in waiting],
        date=str(c.local(t.station, r.placed).date()),
    )


def cost(t, debits, credits=0):
    ensure(0 <= credits <= debits, "本次抵扣超过可计数量。")
    count = debits - credits
    tiers = []
    amount = Decimal(0)
    lo = 0
    for step in t.tiers:
        if count <= lo:
            break
        hi = min(count, step["through"] or count)
        line = cash((hi - lo) * Decimal(step["rate"]), t.currency)
        amount += line
        tiers.append(
            dict(
                first=lo + 1,
                last=hi,
                units=hi - lo,
                rate=step["rate"],
                amount=formatted(line, t.currency),
            )
        )
        lo = hi
    ensure(count == lo, "当前分档未覆盖全部应计量。")
    total = max(amount, Decimal(t.terms["floor"])) if count else amount
    if t.terms["cap"]:
        total = min(total, Decimal(t.terms["cap"]))
    require_amount(total, t.currency, positive=False)
    return dict(
        credits=credits,
        units=count,
        tiers=tiers,
        subtotal=formatted(amount, t.currency),
        total=formatted(total, t.currency),
    )

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Contractual day counting in the terminal's local time. No implicit exclusions."""

from datetime import date
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.utils import timezone

from ..boards.freight import amount_text, ensure
from ..contracts.calendar import Days, offset
from ..models import Stage
from ..money import distribute, formatted, require_amount
from ..sea.loads import active
from .models import Assessment

METHODS = {
    "weight": "实际货重|Weight",
    "volume": "实装体积|Volume",
    "pieces": "包装件数|Pieces",
    "equal": "按票平均|Equal by job",
}
SIDES = {"AR": "应收|Receivable", "AP": "应付|Payable"}
STATES = {
    "watch": "跟踪中|Tracking",
    "review": "待核定|Review",
    "approved": "可入账|Approved",
    "posted": "已计费|Charged",
    "disputed": "异议中|Disputed",
    "void": "已取消|Cancelled",
}
TYPES = ("combined", "demurrage", "detention")
EXTERNAL = ("contract", "available", "earliest")


def today(a):
    return timezone.localdate(timezone=ZoneInfo(a.tariff.calendar.zone))


def relevant(u):
    rows = {}
    for item in active(u):
        j = item.part.shipment
        row = rows.setdefault(
            j.pk,
            dict(
                job=j.pk,
                number=j.number,
                hbl=j.hbl,
                weight=Decimal(0),
                volume=Decimal(0),
                pieces=0,
                equal=1,
            ),
        )
        row["weight"] += item.weight
        row["volume"] += item.volume
        row["pieces"] += item.packages
    return [
        dict(x, weight=amount_text(x["weight"]), volume=amount_text(x["volume"]))
        for _, x in sorted(rows.items())
    ]


def unique(u, r, side):
    kinds = (
        TYPES if r.kind == "combined" else ((r.kind, "combined") if r.kind in TYPES else [r.kind])
    )
    q = Assessment.objects.filter(
        unit=u, side=side, tariff__flow=r.flow, tariff__kind__in=kinds
    ).exclude(state="void")
    ensure(not q.exists(), "同一箱的该方向和费用已立项。合并计费与分段计费不能并存。")


def conditions(u, r, party, day, regime):
    c = u.booking.consol
    ensure(r.start <= day <= r.end, "计价日超出合同期间。")
    ensure(
        r.location == (c.origin if r.flow == "export" else c.destination), "收费地点与运输段不符。"
    )
    ensure(not r.carrier or r.carrier.casefold() == c.carrier.casefold(), "承运人不匹配。")
    ensure(not r.equipment or r.equipment == u.equipment, "设备类型不符。")
    ensure(not r.party_id or r.party_id == party.pk, "往来单位不符。")
    ensure(
        party.active
        and u.booking.service != "loose"
        and u.state not in ("advised", "open", "void"),
        "请选择已封装的有效集装箱和在用往来单位。",
    )
    ensure(
        not u.contents.filter(
            voided="", part__shipment__stage__in=(Stage.CANCELLED, Stage.CLOSED)
        ).exists(),
        "涉及单票已取消或结案，不能发起计费。",
    )
    ensure(
        regime == "contract" or r.location.startswith("US"),
        "美国港区专用核验仅用于美国实际作业地点。",
    )


def facts(a):
    r = a.tariff
    tz = ZoneInfo(r.calendar.zone)
    entries = {v.stage: v for v in a.unit.events.filter(stage__in=(r.start_event, r.stop_event))}
    result = {}
    for key, stage in (("start", r.start_event), ("end", r.stop_event)):
        if stage in EXTERNAL:
            if key in a.manual:
                result[key] = dict(event=stage, **a.manual[key])
        elif e := entries.get(stage):
            result[key] = dict(
                event=stage,
                date=str(timezone.localdate(e.at, timezone=tz)),
                at=e.at.isoformat(),
                evidence=e.evidence,
                id=e.pk,
            )
    return result


def override(a, d):
    dates = {}
    for name, evt in [("start", a.tariff.start_event), ("end", a.tariff.stop_event)]:
        if evt in EXTERNAL and d.get(name):
            ensure(
                d[name] <= today(a) and d[name + "_proof"],
                "计时节点需为已发生的业务日，并提供依据。",
            )
            dates[name] = dict(date=str(d[name]), evidence=d[name + "_proof"])
        elif d.get(name + "_proof"):
            ensure(False, "请补齐凭据对应的日期。")
    a.manual = dates
    used = facts(a)
    ensure(
        "start" in used or "end" not in used or a.tariff.start_event in EXTERNAL,
        "尚未记录起算节点。",
    )
    if "start" in used and "end" in used:
        ensure(used["end"]["date"] >= used["start"]["date"], "结束日早于起算日。")
    return dates


def spans(rows):
    prior = None
    out = []
    for x in sorted(rows, key=lambda x: x["start"]):
        ensure(
            x["end"] >= x["start"] and (not prior or prior < x["start"]),
            "排除日期应有序且互不重叠。",
        )
        prior = x["end"]
        out.append(dict(start=str(x["start"]), end=str(x["end"]), reason=x["reason"]))
    return out


def daily(r, begin, stop, exclude):
    ensure(begin <= stop and (stop - begin).days <= 36500, "请核对计费起止日期。")
    cal = Days(r.calendar)
    free_seen = charged = 0
    total = Decimal(0)
    rows = []
    first = last = free_start = free_end = first_charged = None
    omitted = iter(exclude)
    pause = next(omitted, None)
    tier = 0
    # Also resolve the end of the free period for units which are still on site.
    d = begin
    while True:
        key = str(d)
        while pause and pause["end"] < key:
            pause = next(omitted, None)
        reason = ""
        value = Decimal(0)
        step = None
        if d == begin and not r.include_start:
            code = "outside"
        elif pause and pause["start"] <= key:
            code = "exempt"
            reason = pause["reason"]
        elif free_seen < r.free:
            if r.free_days == "calendar" or cal.working(d):
                free_seen += 1
                free_start = free_start or key
                free_end = key
                code = "free"
            else:
                code = "closed"
        elif r.charge_days == "calendar" or cal.working(d):
            first_charged = first_charged or key
            code = "charge"
            if d <= stop and (d != stop or r.include_end):
                charged += 1
                while r.steps[tier]["until"] and r.steps[tier]["until"] < charged:
                    tier += 1
                step = tier + 1
                value = Decimal(r.steps[tier]["rate"])
                total += value
                first = first or key
                last = key
        else:
            code = "closed"
        if d <= stop:
            if d == stop and not r.include_end:
                code = "outside"
                reason = ""
            rows.append(
                dict(
                    date=key,
                    status=code,
                    rate=formatted(value, r.currency),
                    step=step,
                    reason=reason,
                )
            )
        if d >= stop and first_charged:
            break
        ensure((d - begin).days < 36501, "请核对免费期限及例外安排。")
        d = offset(d, 1)
    return dict(
        first_charge=first,
        last_charge=last,
        charge_days=charged,
        free_start=free_start,
        free_end=free_end,
        next_charge=first_charged,
        free_used=sum(1 for row in rows if row["status"] == "free"),
        total=str(require_amount(total, r.currency, positive=False)),
        days=rows,
    )


def calculate(a, until=None):
    events = facts(a)
    if "start" not in events:
        return None
    start = date.fromisoformat(events["start"]["date"])
    actual = "end" in events
    stop = date.fromisoformat(events["end"]["date"]) if actual else until or today(a)
    if not actual and stop < start:
        return None
    r = a.tariff
    summary = daily(r, start, stop, a.exclusions)
    return {
        **summary,
        "start": str(start),
        "end": str(stop),
        "actual": actual,
        "events": events,
        "rule": r.rule,
        "agreement": r.agreement,
        "steps": r.steps,
        "basis": r.source,
        "calendar": r.calendar.code,
        "zone": r.calendar.zone,
        "calendar_revision": r.calendar.version,
        "jobs": relevant(a.unit),
        "mbl": a.unit.booking.consol.mbl,
        "unit": a.unit.code,
        "currency": r.currency,
        "price_date": str(a.price_date),
        "party": a.party.name,
        "authority": a.authority,
        "responsibility": a.responsibility,
        "side": a.side,
        "regime": a.regime,
        "kind": r.kind,
        "flow": r.flow,
        "include_start": r.include_start,
        "include_end": r.include_end,
        "free_days": r.free_days,
        "charge_basis": r.charge_days,
        "equipment": a.unit.equipment,
        "free": r.free,
        "excluded": a.exclusions,
        "location": r.location,
        "method": a.method,
    }


def allocated(result, amount):
    jobs = result["jobs"]
    shares = distribute(amount, [Decimal(j[result["method"]]) for j in jobs], result["currency"])
    return [
        dict(job=j["job"], number=j["number"], basis=str(j[result["method"]]), amount=str(value))
        for j, value in zip(jobs, shares, strict=True)
    ]


def snapshot(a):

    conditions(a.unit, a.tariff, a.party, a.price_date, a.regime)
    x = calculate(a)
    ensure(x and x["actual"], "计费前请先取得完整的实际交接凭据。")
    ensure(x["end"] <= str(today(a)), "尚未到达结束日。")
    relief = sum(
        (
            v or Decimal(0)
            for v in a.disputes.filter(answered__isnull=False).values_list("reduction", flat=True)
        ),
        Decimal(0),
    )
    net = Decimal(x["total"]) - relief
    ensure(net >= 0, "累计减免已超过原值，请核查免计期间。")
    return dict(
        x,
        net=formatted(net, a.currency),
        reduction=formatted(relief, a.currency),
        allocations=allocated(x, net),
    )


def digest(x):
    import json
    from hashlib import sha256

    return sha256(
        json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Deterministic evidence for a billing period. Compute credits before applying rate tiers."""

from collections import defaultdict, deque
from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.utils import timezone

from ..boards.freight import amount_text, canonical_digest, ensure
from ..money import cash, distribute, formatted, require_amount
from ..records import ensure_open
from . import common as c
from . import pricing as rates
from . import railclock as clock
from . import stays
from .models import RailDebit, RailOrder, RailStay, RailVoucher

SLUG = "rail-settlements"
LIVE = ("draft", "approved", "issued", "disputed")
PROFILES = {
    "contract": "双方合同|Contract",
    "us": "美国一级铁路滞期资料检查|US Class I car details",
}
STATES = {
    "draft": "待复核|In review",
    "approved": "待开账|Approved",
    "issued": "已开账|Posted",
    "disputed": "异议中|Disputed",
    "rejected": "已退回|Rejected",
    "void": "已撤销|Void",
}
REASONS = {
    "late": "超过同类第 80 百分位|Above prior P80",
    "amount": "对方金额不符|Counterparty total differs",
    "delegate": "另列付款责任|Verify third party payer",
    "credit": "使用其他车箱免费量|Uses transferred allowances",
}
ZERO = Decimal(0)


def scope(t, start, end, items, bill):
    ensure(
        start <= end <= c.local(t.station, timezone.now()).date() and (end - start).days <= 365,
        "请核对当地交还日期，账期不能覆盖未来或超过 366 日。",
    )
    zone = ZoneInfo(t.station.zone)
    first = datetime.combine(start, time.min, zone)
    stop = datetime.combine(end + timedelta(days=1), time.min, zone)
    ids = [x["stay"].pk if hasattr(x["stay"], "pk") else x["stay"] for x in items]
    ensure(len(ids) == len(set(ids)), "同一在站记录重复。")
    q = RailStay.objects.filter(
        workspace=t.workspace,
        station=t.station,
        operator=t.operator,
        purpose=t.purpose,
        box__isnull=t.equipment == "wagon",
        state="closed",
        ended__gte=first,
        ended__lt=stop,
        placed__gte=datetime.combine(t.start, time.min, zone),
        placed__lt=datetime.combine(t.end + timedelta(days=1), time.min, zone),
    )
    occupied = RailDebit.objects.filter(
        workspace=t.workspace, direction=t.direction, service=t.service, active=True
    )
    other = t.bills.filter(state__in=LIVE, start__lte=end, end__gte=start)
    if bill:
        occupied = occupied.exclude(bill=bill)
        other = other.exclude(pk=bill.pk)
    if t.terms["pool"]:
        ensure(not other.exists(), "共用免费量的账期不能重叠。")
        ensure(not occupied.filter(stay__in=q).exists(), "同一账期已有收费记录，请核对完整范围。")
    elif ids:
        q = q.filter(pk__in=ids)
    q = q.exclude(pk__in=occupied.values("stay_id"))
    data = list(
        q.select_related("station", "operator", "wagon", "box")
        .prefetch_related("shares__order__shipment")
        .order_by("ended", "pk")[:201]
    )
    ensure(data and len(data) <= 200, "没有可用的已核交还记录或超出单次 200 条，请核实或缩小范围。")
    ensure(
        not ids or set(ids) == {x.pk for x in data},
        "请选择完整账期内未重复计费且符合合同的已核记录。",
    )
    return data


def facts(r, t, profile):
    rates.applies(t, r)
    ensure(not r.waivers.filter(tariff=t, state="draft").exists(), "存在待核准停计。")
    release = r.releases.filter(state="active").first()
    ensure(release and release.at == r.ended, "交还依据不符。")
    if profile == "us":
        ensure(
            t.service == "demurrage" and not r.box_id and r.station.place.startswith("US"),
            "请核对美国车皮滞期业务范围。",
        )
        ensure(
            r.eta and (r.purpose == "empty" or r.region),
            "请提供首次预计到达、适用的发站州和交接依据。",
        )
        ensure(r.wagon.scheme == "mark", "请核实报告标记与车号。")
    times = {
        k: clock.iso(getattr(r, k)) if getattr(r, k) else None
        for k in ("eta", "interchange", "constructive", "notified", "ordered", "placed", "ended")
    }
    flags = []
    minutes = stays.elapsed(r.placed, r.ended)
    if r.forecast.get("p80") and minutes > r.forecast["p80"]:
        flags.append("late")
    if t.direction == "AR" and any(x["customer"] != t.party_id for x in r.facts["cargo"]):
        flags.append("delegate")
    events = dict(
        r.facts,
        reference=r.reference,
        care=r.care,
        region=r.region,
        location=r.location,
        notification=r.notification,
        times=times,
        received_by=release.counterparty,
        release=release.reference,
        loaded=bool(r.facts["cargo"]),
    )
    return dict(
        id=r.pk,
        number=r.number,
        identity=r.identity,
        basis=r.basis,
        release=release.number,
        history=r.forecast,
        minutes=minutes,
        flags=flags,
        events=events,
        signature=canonical_digest(
            release.reference, release.evidence, release.decision, release.reviewer_id
        ),
        clock=clock.assess(t, r, r.ended),
    )


def extras(t, entries, available, bill):
    definitions = {x["code"]: x for x in t.charges}
    live = RailVoucher.objects.filter(workspace=t.workspace, direction=t.direction, active=True)
    if bill:
        live = live.exclude(bill=bill)
    seen = set()
    rows = []
    amounts = defaultdict(Decimal)
    for d in entries:
        key = (d["issuer"], d["reference"], d["line"])
        ensure(
            key not in seen
            and not live.filter(issuer=key[0], reference=key[1], line=key[2]).exists(),
            "服务凭据行已登记。",
        )
        seen.add(key)
        pk = d["stay"].pk if hasattr(d["stay"], "pk") else d["stay"]
        service = definitions.get(d["code"])
        ensure(service and pk in available, "请核对服务代码和对应的设备记录。")
        q = Decimal(d["quantity"])
        price = Decimal(service["rate"])
        amount = require_amount(cash(q * price, t.currency), t.currency)
        rows.append(
            dict(
                d,
                stay=pk,
                quantity=amount_text(q),
                kind=service["kind"],
                unit=service["unit"],
                rate=service["rate"],
                amount=formatted(amount, t.currency),
            )
        )
        amounts[pk] += amount
    return rows, amounts


def allocation(t, r, amount):
    shares = sorted(r.shares.all(), key=lambda s: s.order_id)
    if not shares:
        ensure(r.purpose == "empty", "缺少计费委托。")
        return [
            dict(
                order=None,
                number=t.party.number,
                job="",
                amount=formatted(amount, t.currency),
                basis="1",
            )
        ]
    weights = []
    control = defaultdict(lambda: [Decimal(0), 0])
    for entry in r.facts["cargo"]:
        control[entry["id"]][0] += Decimal(entry["weight"])
        control[entry["id"]][1] += entry["packages"]
    ensure(len(control) == len(shares), "委托明细不符。")
    for row in shares:
        ensure_open(row.order.shipment)
        ensure(control[row.order_id] == [row.weight, row.packages], "分摊数量不符。")
        weights.append({"gross": row.weight, "packages": row.packages, "even": 1}[t.allocation])
    split = distribute(amount, weights, t.currency)
    return [
        dict(
            order=s.order_id,
            number=s.order.number,
            job=s.order.shipment.number,
            amount=formatted(value, t.currency),
            basis=amount_text(w),
        )
        for s, w, value in zip(shares, weights, split, strict=True)
    ]


def transfer(t, items):
    pool = deque()
    for line in items:
        line["carry"] = t.free - line["clock"]["free_used"]
        line["used"] = 0
        if t.terms["pool"] and line["carry"]:
            pool.append(line)
    moves = []
    for line in items:
        needed = line["clock"]["debits"]
        while needed and pool:
            origin = pool[0]
            n = min(needed, origin["carry"] - origin["used"])
            origin["used"] += n
            line["clock"]["credits"] = line["clock"].get("credits", 0) + n
            moves.append(dict(source=origin["number"], to=line["number"], units=n))
            needed -= n
            if origin["carry"] == origin["used"]:
                pool.popleft()
        billed = line["clock"]
        billed.update(clock.cost(t, billed["debits"], billed.get("credits", 0)))
    return moves


def calculate(d, bill=None):
    t = d["tariff"]
    records = scope(t, d["start"], d["end"], d["items"], bill)
    lines = [facts(x, t, d["profile"]) for x in records]
    ensure(sum(len(i["clock"]["rows"]) for i in lines) <= 12000, "请按较短的账期分批核算日明细。")
    additional, amounts = extras(t, d["extras"], {x.pk for x in records}, bill)
    moves = transfer(t, lines)
    total = ZERO
    aggregate = {}
    warnings = set()
    for line, r in zip(lines, records, strict=True):
        value = Decimal(line["clock"]["total"]) + amounts[r.pk]
        total += value
        line["extras"] = formatted(amounts[r.pk], t.currency)
        line["amount"] = formatted(value, t.currency)
        line["splits"] = allocation(t, r, value)
        warnings.update(line["flags"])
        for part in line["splits"]:
            k = part["order"]
            if k not in aggregate:
                aggregate[k] = dict(part, amount=ZERO)
                del aggregate[k]["basis"]
            aggregate[k]["amount"] += Decimal(part["amount"])
    require_amount(total, t.currency, positive=False)
    ensure(total == sum(x["amount"] for x in aggregate.values()), "分摊与账单金额不符。")
    stated = d["stated"]
    if stated is not None:
        stated = require_amount(stated, t.currency, positive=False)
        if stated != total:
            warnings.add("amount")
    for x in aggregate.values():
        x["amount"] = formatted(x["amount"], t.currency)
    return dict(
        tariff=rates.freeze(t),
        start=str(d["start"]),
        end=str(d["end"]),
        items=lines,
        profile=d["profile"],
        extras=additional,
        transfers=moves,
        shares=list(aggregate.values()),
        warnings=sorted(warnings),
        stated=formatted(stated, t.currency) if stated is not None else None,
        total=formatted(total, t.currency),
        currency=t.currency,
    )


def inputs(r):
    return dict(
        tariff=r.tariff,
        profile=r.profile,
        start=r.start,
        end=r.end,
        stated=r.stated,
        items=[dict(stay=i["id"]) for i in r.facts["items"]],
        extras=r.facts["extras"],
    )


def jobs(r):
    keys = {s["order"] for s in r.facts["shares"] if s["order"]}
    result = {
        x.pk: x
        for x in RailOrder.objects.filter(workspace=r.workspace, pk__in=keys).select_related(
            "shipment"
        )
    }
    ensure(keys == set(result), "账单委托与当前公司不符。")
    for x in result.values():
        ensure_open(x.shipment)
    return result

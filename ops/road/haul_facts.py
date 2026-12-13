# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reconstruct the occupied legs, charges and proof requirements from trip events."""

from collections import Counter
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, ensure
from ..money import apportion, digits, distribute, formatted, rounded
from ..movement import Category
from . import dispatch, proofs, roster
from . import hauling as a
from .models import RoadSignal

ZERO = Decimal(0)
MILE = Decimal("1.609344")
FINAL = ("complete", "closed")


def outline(r, stops, actual):
    if not actual:
        for i, s in enumerate(r.snapshot["stops"], 1):
            yield dict(
                seq=i,
                kind=s["kind"],
                order=s["order_id"],
                km=Decimal(s["km"]),
                drive=s["drive"],
                arrive=datetime.fromisoformat(s["arrival"]),
                work=datetime.fromisoformat(s["work"]),
                leave=datetime.fromisoformat(s["end"]),
                real=None,
            )
        return
    last = r.opening
    for x in stops:
        if x.state == "void":
            continue
        ensure(
            x.arrived and x.departed and x.meter is not None and x.meter >= last,
            "缺少连续的到离场及里程实绩。",
        )
        yield dict(
            seq=x.sequence,
            kind=x.kind,
            order=x.order_id,
            km=x.meter - last,
            drive=x.details.get("observed_drive", 0),
            arrive=x.arrived,
            work=x.started or x.departed,
            leave=x.departed,
            real=x,
        )
        last = x.meter
    ensure(last == r.closing, "实驶里程与回场不符。")


def goods_weight(order):
    return order.gross or Decimal(1)


def quantity(r, stops, orders, *, actual, card, order=None, driver=None):
    timing = next((x for x in card.terms if x["basis"] in ("wait", "dwell")), {})

    def duration(first, last):
        if last <= first:
            return 0
        if timing.get("partial") == "start":
            return roster.minutes(last - first)
        return int((last - first).total_seconds() // 60)

    selected = [order] if order else list(orders.values())
    facts = Counter()
    facts.update(
        dict(
            base=1,
            weight=sum(o.weight for o in selected),
            volume=sum(o.volume for o in selected),
            pallet=sum(o.pallets for o in selected),
            cold=sum(o.category == Category.COLD for o in selected),
            pieces=sum(o.accepted if actual else o.packages for o in selected),
            elapsed=roster.minutes((r.ended - r.began) if actual else (r.end - r.start)),
        )
    )
    metrics = {}
    clock = []
    loaded = {}
    weights = Counter()
    drops = Counter()
    warnings = []
    distances = []
    first = last = None
    if actual:
        signals = {x.stop_id: x for x in RoadSignal.objects.filter(stop__run=r)}
    for event in outline(r, stops, actual):
        kind, key = event["kind"], event["order"]
        km = event["km"]
        site = event["real"]
        if loaded:
            pks = sorted(loaded)
            parts = apportion(km, [goods_weight(orders[k]) for k in pks], 3)
            for k, part in zip(pks, parts, strict=True):
                weights[k] += part
            portion = dict(zip(pks, parts, strict=True))
        else:
            portion = {}
        if not order or order.pk in loaded:
            facts["km"] += km
            facts["empty" if not loaded else "loaded"] += km
            facts["drive"] += event["drive"]
            share = portion.get(order.pk, ZERO) if order else km
            facts["shared"] += share
            if km:
                distances.append(
                    dict(
                        seq=event["seq"],
                        km=num(km),
                        orders=len(loaded),
                        share=num(share),
                        drive=event["drive"],
                    )
                )
        if key is None:
            continue
        if not order or key == order.pk:
            facts[kind] += 1
            if kind == "drop":
                drops[key] += 1
                if drops[key] > 1:
                    facts["repeat"] += 1
            start = event["arrive"]
            if first is None:
                first = start
            last = event["leave"]
            charge_from = start
            if timing.get("clock") == "slot":
                early = (
                    dispatch.allowance(site)[0]
                    if site
                    else (orders[key].ready if kind == "pickup" else orders[key].due_from)
                )
                charge_from = max(start, early)
            wait = duration(charge_from, event["work"])
            dwell = duration(charge_from, last)
            signal = signals.get(site.pk) if site else None
            entered = signal.entered if signal else None
            gap = roster.minutes(entered - start) if entered else None
            if signal and (signal.status == "mismatch" or (gap is not None and abs(gap) > 10)):
                warnings.append("站次 " + str(site.sequence) + " 位置与登记时间需核对")
            clock.append(
                dict(
                    seq=event["seq"],
                    site=(
                        site.place.code
                        if site
                        else orders[key].loading.code
                        if kind == "pickup"
                        else orders[key].unloading.code
                    ),
                    kind=kind,
                    arrive=start.isoformat(),
                    charge_from=charge_from.isoformat(),
                    work=event["work"].isoformat(),
                    leave=last.isoformat(),
                    wait=wait,
                    dwell=dwell,
                    entered=entered.isoformat() if entered else "",
                    gap=gap,
                )
            )
        if kind == "pickup":
            if not actual or site.packages:
                loaded[key] = orders[key]
        elif kind in ("drop", "return") and (not actual or site.state != "diverted"):
            loaded.pop(key, None)
    ensure(not loaded, "仍有未交接的在车货物。")
    if order and order.chassis_id:
        zone = ZoneInfo(order.loading.zone)
        facts["chassis"] = (last.astimezone(zone).date() - first.astimezone(zone).date()).days + 1
    facts["mile"] = rounded(Decimal(facts["km"]) / MILE, 6)
    if driver:
        if actual:
            key = "driven" if driver == r.shift.driver else "shared"
            facts["drive"] = (
                roster.elapsed(r.shift, r.ended)[key] - roster.elapsed(r.shift, r.began)[key]
            )
        elif r.shift.partner_id:
            # Quote only once actual driving has been attributed to each team member.
            facts["drive"] = 0
            warnings.append("预排搭班实驾分钟尚未分配")
    if actual and not order:
        ensure(
            facts["km"] == Decimal(r.snapshot["actual_km"])
            and facts["empty"] == Decimal(r.snapshot["actual_empty"]),
            "车辆空驶分段与实绩不符。",
        )
    for k in a.MEASURES:
        if k in ("wait", "dwell"):
            metrics[k] = [(str(x["seq"]) + " · " + x["site"], x[k]) for x in clock]
        else:
            metrics[k] = [("", facts[k])]
    return metrics, clock, distances, weights, warnings


def documents(r, selected, stops, card):
    batches = (
        r.events.filter(kind="batch", stop__order_id__in=selected)
        .select_related("stop")
        .prefetch_related("receipts")
        .order_by("pk")
    )
    covered = Counter()
    docs = []
    gaps = []
    for batch in batches:
        covered[batch.stop_id] += batch.pieces
        rows = list(batch.receipts.all())
        current = next((x for x in rows if x.state == "active"), None)
        ensure(current, "缺少有效交接凭据。")
        proofs.verify(current)
        if any(x.state == "draft" for x in rows) or current.review_needed:
            gaps.append(current.number + " · 待核实")
        if not current.signature and card.documents in ("signature", "both"):
            gaps.append(current.number + " · 缺签名")
        if not current.photo and card.documents in ("photo", "both"):
            gaps.append(current.number + " · 缺影像")
        docs.append(
            dict(
                number=current.number,
                version=current.version,
                pieces=batch.pieces,
                receipt=current.reference,
                sequence=batch.stop.sequence,
                hashes=[current.signed_hash, current.photo_hash],
            )
        )
    for x in stops:
        if x.order_id in selected and x.packages != covered[x.pk]:
            gaps.append(str(x.sequence) + " · 交接数量不符")
    return docs, gaps


def division(orders, total, weights, currency):
    rows = sorted(orders, key=lambda x: x.pk)
    basis = [weights[o.pk] for o in rows]
    if not any(basis):
        basis = [goods_weight(o) for o in rows]
    return [
        dict(
            order=o.number,
            id=o.pk,
            shipment=o.shipment_id,
            basis=num(w),
            amount=formatted(v, currency),
        )
        for o, w, v in zip(rows, basis, distribute(total, basis, currency), strict=True)
    ]


def price(r, order=None, driver=None):
    actual = r.state in FINAL
    ensure(actual or r.state in ("planned", "offered", "accepted"), "请选择未出发或已完成的运次。")
    stops = dispatch.timeline(r)
    orders = {x.order_id: x.order for x in stops if x.kind == "pickup"}
    ensure(orders and (not order or order.pk in orders), "委托与运次不符。")
    if driver:
        ensure(driver in r.shift.crew and not order, "请核对驾驶人员。")
    pickup = next(
        (x for x in stops if order and x.order_id == order.pk and x.kind == "pickup"), None
    )
    at = (pickup.arrived if actual else pickup.arrival) if pickup else None
    card, date = a.choose(r, order, driver, at=at)
    scope = dict(order=order, driver=driver, card=card)
    values, clock, distances, weights, warnings = quantity(r, stops, orders, actual=actual, **scope)
    selected = [order] if order else list(orders.values())
    if actual:
        docs, gaps = documents(r, [x.pk for x in selected], stops, card)
        for x in selected:
            ensure(
                x.state == "complete" and x.accepted + x.shortage + x.returned == x.packages,
                "委托未完成核对。",
            )
            if x.shortage or x.returned:
                warnings.append(f"{x.number} · 短少 {x.shortage} · 回送 {x.returned}")
        if r.shift.flagged:
            gaps.append("班次异常未解决")
        if driver and r.shift.state != "ended":
            gaps.append("签约司机结算需班次收车")
    else:
        docs, gaps = [], ["预排不可入账"]
    currency = card.currency
    lines, total = a.compute(card, values)
    baseline = None
    if actual:
        base, *_ = quantity(r, stops, orders, actual=False, **scope)
        if not (driver and r.shift.partner_id and any(x["basis"] == "drive" for x in card.terms)):
            _, base_total = a.compute(card, base)
            baseline = formatted(base_total, currency)
    shares = division(selected, total, weights, currency)
    data = dict(
        actual=actual,
        run=r.number,
        run_version=r.version,
        reference=card.reference,
        rate_version=card.version,
        party=card.party.name,
        side=card.side,
        date=date.isoformat(),
        driver=driver.code if driver else "",
        order=order.number if order else "",
        amount=formatted(total, currency),
        baseline=baseline,
        currency=currency,
        precision=digits(currency),
        terms=card.terms,
        lines=lines,
        shares=shares,
        waits=clock,
        legs=distances,
        proofs=docs,
        warnings=warnings,
        gaps=gaps,
    )
    return card, data, canonical_digest(data)

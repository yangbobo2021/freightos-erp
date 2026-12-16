# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Explicit customer projection shared by quote handoff and customer access."""

import hashlib
import json
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .. import pricing
from ..access import Conflict
from ..correspondence import require_current
from ..money import unit_text


def dates(rate, booking, ready, deadline, manual):
    today = timezone.localdate()
    start = max(ready or today, today)
    if rate and start > rate.valid_until:
        raise ValidationError({"ready_on": "运价不能覆盖本次货好日期。"})
    if booking:
        arrival = booking["arrival"]
        start = date.fromisoformat(booking["departure"])
        method = "calendar"
    elif rate:
        if (date.max - start).days < rate.transit_days:
            raise ValidationError({"ready_on": "请核对运价对应的货好日期。"})
        arrival = (start + timedelta(days=rate.transit_days)).isoformat()
        method = "rate"
    else:
        if manual and manual < start:
            raise ValidationError({"estimated_on": "预计抵达不能早于货好日或今天。"})
        arrival = manual.isoformat() if manual else None
        method = "manual" if manual else "unknown"
    if deadline and arrival and arrival > deadline:
        raise ValidationError("预计抵达晚于客户期限，请重新核实运输方案。")
    return dict(
        estimated=arrival,
        requested=deadline,
        basis=method,
        start=start.isoformat(),
        rate_version=rate.version if rate else None,
        days=rate.transit_days if rate else None,
    )


def terms(form, attrs, rate, enquiry):
    if form.instance:
        deadline = form.instance.timing.get("requested")
    else:
        deadline = enquiry.fields.get("deliver_by") if enquiry else None
    estimated = form.value(attrs, "estimated_on") if not rate else None
    attrs["estimated_on"] = estimated
    attrs["timing"] = dates(
        rate, attrs["contract_snapshot"], form.value(attrs, "ready_on"), deadline, estimated
    )


def readiness(q):
    today = timezone.localdate()
    timing = q.timing
    codes = []
    if q.rate_id and timing.get("rate_version") and not q.contract_snapshot:
        if not q.rate.active or not q.rate.valid_from <= today <= q.rate.valid_until:
            codes.append("rate")
        elif q.rate.version != timing["rate_version"]:
            codes.append("changed")
    if target := timing.get("requested"):
        if not timing["estimated"]:
            codes.append("unrated")
        elif target < today.isoformat() or (
            timing["basis"] == "rate"
            and max(q.ready_on or today, today).toordinal() + timing["days"]
            > date.fromisoformat(target).toordinal()
        ):
            codes.append("deadline")
    if timing.get("estimated") and timing["estimated"] < today.isoformat():
        codes.append("estimate")
    return codes


def current(q):
    from ..rfq.purchase import confirm

    require_current(q)
    confirm(q)
    if not q.customer.active:
        raise ValidationError("客户已停用。")
    codes = set(readiness(q)) - {"changed"}
    if "rate" in codes:
        raise Conflict("引用运价已停用或失效，请重新核价。")
    if "unrated" in codes:
        raise ValidationError("客户指定了到达日，请先核实并录入预计到达日。")
    if codes:
        raise Conflict("估算抵达日期或承诺期限已不可用，请重新核对。")


def projection(q):
    public = []
    for index, line in enumerate(pricing.breakdown(q)):
        if Decimal(line["sell"]) <= 0:
            continue
        unit = q.sell
        basis = q.basis
        if index:
            service = q.surcharges[index - 1]
            unit = service["sell"]
            if service["basis"] != "freight":
                basis = service["basis"]
        calc = line.get("rated", {}).get("sell", {})
        units = calc.get("units", line["units"])
        price = unit_text(calc.get("unit", unit))
        public.append(
            dict(
                freight=index == 0,
                item=line["item"],
                basis=basis,
                units=units,
                price=price,
                currency=line["currency"],
                total=line["sell"],
                minimum=index == 0 and Decimal(units) * Decimal(price) < q.minimum_sell,
            )
        )
    return dict(
        number=q.number,
        customer=q.customer_snapshot["name"],
        mode=q.mode,
        direction=q.direction,
        category=q.category,
        origin=q.origin,
        destination=q.destination,
        carrier=q.carrier,
        valid_until=q.valid_until.isoformat(),
        ready=q.ready_on.isoformat() if q.ready_on else None,
        expected=q.timing.get("estimated"),
        requested=q.timing.get("requested"),
        terms=q.customer_terms,
        goods=q.goods,
        equipment=q.equipment,
        quantity=q.quantity,
        weight=str(q.weight) if q.weight is not None else None,
        volume=str(q.volume) if q.volume is not None else None,
        lines=public,
        totals={ccy: v["sell"] for ccy, v in pricing.totals(q).items() if Decimal(v["sell"]) > 0},
    )


def canonical(body):
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def checksum(body):
    return hashlib.sha256(canonical(body)).hexdigest()

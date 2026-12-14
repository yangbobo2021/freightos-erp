# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Fold signed ledger events through a local business day. Never use today's payment state."""

import hashlib
import json
from datetime import date
from decimal import Decimal
from itertools import groupby
from operator import itemgetter

from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..ledger import BUCKETS, DIRECTIONS, ZERO, age_band
from ..localization import message as localized
from ..models import CURRENCIES
from ..money import formatted
from .models import AccountEntry, FundsMovement

FIELDS = (
    "opening",
    "transfer",
    "booked",
    "credits",
    "tax",
    "bank",
    "reversed",
    "fx_applied",
    "fx_cash",
    "offset",
    "restored",
    "closing",
    "advance_opening",
    "advances",
    "refunds",
    "available",
    "cash",
    "overdue",
    *BUCKETS,
)


class Interval(serializers.Serializer):
    direction = serializers.ChoiceField(choices=DIRECTIONS, default="AR")
    as_of = serializers.DateField(default=timezone.localdate)
    from_on = serializers.DateField(required=False)
    currency = serializers.ChoiceField(choices=CURRENCIES, required=False)
    party = serializers.CharField(required=False, max_length=160)
    q = serializers.CharField(required=False, max_length=160)

    def validate(self, d):
        end = d["as_of"]
        d.setdefault("from_on", end.replace(day=1))
        if d["from_on"] > end or end > timezone.localdate():
            raise ValidationError("请检查起止日，截止日不能晚于今天。")
        if "party" in d and "currency" not in d:
            raise ValidationError("查阅单位对账单时须指定币种。")
        if "party" in d:
            d.pop("q", None)
        return d


def scope(data, detail=False):
    parser = Interval(data=data)
    parser.is_valid(raise_exception=True)
    result = parser.validated_data
    if detail and not result.get("party"):
        raise ValidationError("请指定往来单位和币种。")
    return result


def fresh(currency, party=""):
    return {
        **dict.fromkeys(FIELDS, ZERO),
        "items": 0,
        "count": 0,
        "inferred": False,
        "currency": currency,
        "party": party,
    }


def display(row, currency):
    return {
        k: formatted(v, currency)
        if isinstance(v, Decimal)
        else str(v)
        if isinstance(v, date)
        else v
        for k, v in row.items()
    }


def filter_for(period):
    if period.get("party"):
        return {"party": period["party"], "currency": period["currency"]}
    params = {}
    if period.get("q"):
        params["party__icontains"] = period["q"]
    if period.get("currency"):
        params["currency"] = period["currency"]
    return params


def postings(ws, period):
    keys = filter_for(period)
    return (
        AccountEntry.objects.filter(
            workspace=ws,
            charge__direction=period["direction"],
            effective_on__lte=period["as_of"],
            **{"charge__" + k: v for k, v in keys.items()},
        )
        .values(
            "id",
            "created_at",
            "charge_id",
            "charge__number",
            "charge__party",
            "charge__currency",
            "charge__item",
            "charge__due_on",
            "charge__opening_balance__issued_on",
            "charge__shipment_id",
            "charge__shipment__number",
            "reference",
            "key",
            "effective_on",
            "inferred",
            "event",
            "delta",
            "tax_delta",
            "payment__remittance_id",
            "payment__bank_share__bank_amount",
            "payment__remittance__number",
            "payment__remittance__funds_move__kind",
        )
        .order_by("charge_id", "effective_on", "id")
        .iterator(chunk_size=500)
    )


def foreign_cash(ws, period):
    # Filter by bank currency separately. A receipt may be the only activity
    # denominated in this currency for the counterparty.
    return (
        AccountEntry.objects.filter(
            workspace=ws,
            charge__direction=period["direction"],
            event__in=("payment", "reversal"),
            effective_on__range=(period["from_on"], period["as_of"]),
            payment__bank_share__bank_amount__gt=0,
            **{"payment__remittance__" + k: v for k, v in filter_for(period).items()},
        )
        .select_related("charge__shipment", "payment__bank_share", "payment__remittance")
        .order_by("id")
        .iterator(chunk_size=300)
    )


def cash_events(ws, period):
    f = filter_for(period)
    return (
        FundsMovement.objects.filter(
            workspace=ws,
            kind__in=("advance", "refund"),
            remittance__paid_on__lte=period["as_of"],
            **{"order__" + k: v for k, v in f.items()},
        )
        .select_related("remittance", "order__shipment")
        .order_by("id")
        .iterator(chunk_size=300)
    )


def period_report(ws, period):
    start, end = period["from_on"], period["as_of"]
    side = period["direction"]
    detail = bool(period.get("party"))
    groups = {}
    ledger = []
    unpaid = []

    def account(party, code):
        key = (party, code)
        if key not in groups:
            groups[key] = fresh(code, party)
        return groups[key]

    def add(row, day, sort, kind, value=ZERO, funds=ZERO, tax=ZERO, **note):
        if day < start:
            row["opening"] += value
            row["advance_opening"] += funds
            return
        row["items"] += 1
        row["tax"] += tax
        if kind in ("opening", "opening_return"):
            row["transfer"] += value
        elif kind == "invoice":
            row["booked"] += value
        elif kind in ("credit", "void"):
            row["credits"] -= value
        elif kind == "payment":
            row["bank"] -= value
        elif kind == "reversal":
            row["reversed"] += value
        elif kind in ("fx_payment", "fx_reversal"):
            row["fx_applied"] -= value
        elif kind in ("fx_cash", "fx_return"):
            row["fx_cash"] += note["cash_delta"]
        elif kind == "offset":
            row["offset"] -= value
        elif kind == "restore":
            row["restored"] += value
        elif kind == "advance":
            row["advances"] += funds
        elif kind == "refund":
            row["refunds"] -= funds
        else:
            raise ValueError("Unsupported ledger entry")
        if detail:
            ledger.append(
                dict(day=day, sort=sort, event=kind, delta=value, funds=funds, tax=tax, **note)
            )

    for pk, entries in groupby(postings(ws, period), key=itemgetter("charge_id")):
        amount = settled = ZERO
        issued = None
        inferred = False
        reference = ""
        for x in entries:
            party, code = x["charge__party"], x["charge__currency"]
            row = account(party, code)
            day = x["effective_on"]
            event = x["event"]
            delta = x["delta"]
            if event in ("invoice", "opening"):
                issued = x["charge__opening_balance__issued_on"] if event == "opening" else day
                reference = x["reference"]
                inferred = x["inferred"]
            if event in ("invoice", "credit", "void", "opening", "opening_return"):
                amount += delta
            else:
                settled -= delta
            if day >= start and x["inferred"]:
                row["inferred"] = True
            offset = x["payment__remittance__funds_move__kind"] == "offset"
            if x["payment__bank_share__bank_amount"] is not None:
                event = "fx_payment" if event == "payment" else "fx_reversal"
            elif offset:
                event = "offset" if event == "payment" else "restore"
            add(
                row,
                day,
                (x["created_at"], 1, x["id"]),
                event,
                delta,
                delta if offset else ZERO,
                x["tax_delta"],
                reference=x["reference"],
                invoice=reference,
                charge=pk,
                number=x["charge__number"],
                item=x["charge__item"],
                shipment=x["charge__shipment_id"],
                job=x["charge__shipment__number"] or "",
                remittance=x["payment__remittance_id"],
                transaction=x["payment__remittance__number"] or "",
                inferred=x["inferred"],
            )
        due = x["charge__due_on"]
        balance = amount - settled
        if not balance:
            continue
        if balance < 0 or not due or not issued:
            raise ValidationError(
                localized("存在日期或余额不一致的费用，请先核对 {0}", x["charge__number"])
            )
        row["count"] += 1
        row["inferred"] |= inferred
        days = (end - due).days
        row[age_band(days)] += balance
        if days > 0:
            row["overdue"] += balance
        if detail:
            unpaid.append(
                display(
                    dict(
                        charge=pk,
                        number=x["charge__number"],
                        shipment=x["charge__shipment_id"],
                        job=x["charge__shipment__number"] or "",
                        item=x["charge__item"],
                        issued=issued,
                        due=due,
                        days=days,
                        invoice=reference,
                        amount=amount,
                        paid=settled,
                        balance=balance,
                        inferred=inferred,
                    ),
                    code,
                )
            )

    for entry in foreign_cash(ws, period):
        charge, transfer = entry.charge, entry.payment.remittance
        share = entry.payment.bank_share.bank_amount
        paid = entry.event == "payment"
        add(
            account(transfer.party, transfer.currency),
            entry.effective_on,
            (entry.created_at, 1, entry.pk),
            "fx_cash" if paid else "fx_return",
            cash_delta=share if paid else -share,
            reference=entry.reference,
            invoice=charge.invoice,
            charge=charge.pk,
            number=charge.number,
            item=charge.item,
            shipment=charge.shipment_id,
            job=charge.shipment.number if charge.shipment_id else "",
            remittance=transfer.pk,
            transaction=transfer.number,
            inferred=entry.inferred,
        )

    for move in cash_events(ws, period):
        order = move.order
        transfer = move.remittance
        if (order.direction == side) != (move.kind == "advance"):
            continue
        row = account(order.party, order.currency)
        add(
            row,
            transfer.paid_on,
            (move.created_at, 0, move.pk),
            move.kind,
            funds=transfer.amount if move.kind == "advance" else -transfer.amount,
            reference=transfer.reference,
            invoice="",
            charge=None,
            number=order.number,
            item="",
            shipment=order.shipment_id,
            job=order.shipment.number,
            remittance=transfer.pk,
            transaction=transfer.number,
            inferred=False,
        )

    result = []
    totals = {}
    for (party, code), r in groups.items():
        r["closing"] = (
            r["opening"]
            + r["transfer"]
            + r["booked"]
            - r["credits"]
            - r["bank"]
            + r["reversed"]
            - r["fx_applied"]
            - r["offset"]
            + r["restored"]
        )
        r["available"] = (
            r["advance_opening"] + r["advances"] - r["refunds"] - r["offset"] + r["restored"]
        )
        r["cash"] = r["bank"] - r["reversed"] + r["advances"] - r["refunds"] + r["fx_cash"]
        if r["closing"] != sum(r[k] for k in BUCKETS) or r["available"] < 0:
            raise ValidationError("对账差额未平，需核查业务日期和登记凭据。")
        if not detail and not any((r["items"], r["closing"], r["available"])):
            continue
        result.append(display(r, code))
        aggregate = totals.setdefault(code, fresh(code))
        for k in (*FIELDS, "count", "items"):
            aggregate[k] += r[k]
        aggregate["inferred"] |= r["inferred"]
    window = {k: str(v) for k, v in period.items()}
    header = dict(period=window, office=ws.name)
    if not detail:
        result.sort(
            key=lambda x: (
                x["currency"],
                -Decimal(x["overdue"]),
                -Decimal(x["closing"]),
                x["party"],
            )
        )
        return dict(
            **header, results=result, totals={k: display(v, k) for k, v in sorted(totals.items())}
        )
    if (
        not result
        or not any(result[0][key] for key in ("items", "count"))
        and not Decimal(result[0]["available"])
    ):
        raise ValidationError("此期间没有往来或期末余额。")
    summary = result[0]
    code = summary["currency"]
    running = Decimal(summary["opening"])
    advance = Decimal(summary["advance_opening"])
    history = []
    for item in sorted(ledger, key=lambda x: (x["day"], x["sort"])):
        del item["sort"]
        running += item["delta"]
        advance += item["funds"]
        history.append(display(dict(**item, balance=running, available=advance), code))
    if running != Decimal(summary["closing"]) or advance != Decimal(summary["available"]):
        raise ValidationError("期末余额与明细不一致。")
    # Keep existing sealed statements byte-for-byte comparable when there was
    # no cutover movement within the statement window.
    if not any(item["event"] in ("opening", "opening_return") for item in history):
        summary.pop("transfer")
    if not any(item["event"].startswith("fx_") for item in history):
        summary.pop("fx_applied")
        summary.pop("fx_cash")
    report = dict(
        **header,
        summary=summary,
        history=history,
        open=sorted(unpaid, key=lambda x: (x["due"], x["charge"])),
    )
    canonical = json.dumps(report, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return {**report, "digest": hashlib.sha256(canonical.encode()).hexdigest()}

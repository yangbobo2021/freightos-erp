# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Live open items grouped by account with independent line paging and complete output."""

import json
from decimal import Decimal
from hashlib import sha256
from itertools import groupby
from operator import itemgetter

from django.db.models import FilteredRelation, Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import Conflict, Scoped
from ..ledger import BUCKETS, DIRECTIONS, ZERO, age_band
from ..models import CURRENCIES, Charge
from ..money import formatted
from ..records import Pagination
from ..report_read import consistent_read
from ..reportbook import export
from .models import ReservedPayment
from .open_balances import open_items


class Scope(serializers.Serializer):
    direction = serializers.ChoiceField(choices=DIRECTIONS, default="AR")
    currency = serializers.ChoiceField(choices=CURRENCIES, allow_blank=True, default="")
    party = serializers.CharField(
        max_length=160, allow_blank=True, default="", trim_whitespace=False
    )
    q = serializers.CharField(max_length=160, allow_blank=True, default="")
    view = serializers.ChoiceField(
        choices=("", "current", "late", "held", "reserved", "free"), default=""
    )
    output = serializers.ChoiceField(choices=("", "print", "xlsx"), default="")
    digest = serializers.CharField(max_length=64, allow_blank=True, default="")


def fresh():
    return {"count": 0, "balance": ZERO, **dict.fromkeys(BUCKETS, ZERO)}


def add(total, days, value):
    total["balance"] += value
    total["count"] += 1
    total[age_band(days)] += value


def as_money(data, currency):
    return {k: formatted(v, currency) if isinstance(v, Decimal) else v for k, v in data.items()}


def accounts(req, criteria, today):
    direction, currency = criteria["direction"], criteria["currency"]
    query = Charge.objects.filter(workspace=req.workspace, state="invoiced", direction=direction)
    if currency:
        query = query.filter(currency=currency)
    if criteria["q"]:
        query = query.filter(party__icontains=criteria["q"])
    entries = (
        query.annotate(
            active=FilteredRelation("payments", condition=Q(payments__reversed_reason="")),
        )
        .order_by("pk")
        .values_list("pk", "party", "currency", "due_on", "amount", "active__amount")
    )
    groups, totals = {}, {}
    for _, items in groupby(entries.iterator(), key=itemgetter(0)):
        _, party, code, due, amount, paid = next(items)
        value = amount - sum((r[-1] for r in items), paid or ZERO)
        key = party, code
        if key not in groups:
            groups[key] = dict(party=party, currency=code, **fresh())
        if code not in totals:
            totals[code] = fresh()
        days = (today - due).days
        add(groups[key], days, value)
        add(totals[code], days, value)
    rows = sorted(groups.values(), key=lambda g: (g["currency"], -g["balance"], g["party"]))
    page = Pagination().paginate_queryset(rows, req)
    return Response(
        dict(
            count=len(rows),
            results=[as_money(g, g["currency"]) for g in page],
            totals={k: as_money(v, k) for k, v in totals.items()},
            date=today,
            direction=direction,
            party="",
            currency=currency,
            lines=[],
        )
    )


def match(c, days, held, reserved, view, terms):
    if (
        view
        and not {
            "current": days <= 0,
            "late": days > 0,
            "held": held,
            "reserved": reserved,
            "free": not held and not reserved,
        }[view]
    ):
        return False
    if terms:
        text = " ".join(
            [c.number, c.invoice, c.job, c.item, c.bill.number if c.bill else ""]
        ).casefold()
        return all(t in text for t in terms)
    return True


def detail(c, days, value, held, reserved):
    return dict(
        id=c.pk,
        version=c.version,
        number=c.number,
        shipment=c.shipment_id,
        shipment__number=c.job or None,
        item=c.item,
        currency=c.currency,
        party=c.party,
        due_on=c.due_on,
        invoice=c.invoice,
        amount=formatted(c.amount, c.currency),
        paid=formatted(c.amount - value, c.currency),
        balance=formatted(value, c.currency),
        days=days,
        held=held,
        reserved=reserved,
        bill=c.bill.pk if c.bill else None,
        bill_number=c.bill.number if c.bill else "",
    )


def update(digest, values):
    digest.update(
        json.dumps(values, default=str, ensure_ascii=False, separators=(",", ":")).encode()
    )
    digest.update(b"\n")


def statement(req, d, today):
    ws, side, code, party = req.workspace, d["direction"], d["currency"], d["party"]
    scope = dict(party=party, currency=code)
    # The digest includes holds and reservations, but never a search or page.
    # Selecting another page of the same live account must keep its identity.
    digest = sha256()
    update(digest, ("open/1", ws.pk, ws.name, today, side, party, code, ws.payment_review))
    reserved = set(
        ReservedPayment.objects.filter(
            workspace=ws,
            active=True,
            charge__party=party,
            charge__currency=code,
            charge__direction=side,
        ).values_list("charge_id", flat=True)
    )
    page = serializers.IntegerField(min_value=1, max_value=1000000).run_validation(
        req.query_params.get("page", 1)
    )
    limit = serializers.IntegerField(min_value=1, max_value=100).run_validation(
        req.query_params.get("limit", 50)
    )
    start = (page - 1) * limit
    terms = d["q"].casefold().split()
    total = fresh()
    matched = fresh()
    lines = []
    for c, value, held in open_items(ws, side, **scope):
        days = (today - c.due_on).days
        pending = c.pk in reserved
        add(total, days, value)
        update(digest, (c, value, held, pending))
        if d["output"] or match(c, days, held, pending, d["view"], terms):
            add(matched, days, value)
            if d["output"] or start < matched["count"] <= start + limit:
                lines.append(detail(c, days, value, held, pending))
    checksum = digest.hexdigest()
    if d["output"] and d["digest"] != checksum:
        raise Conflict("未结明细有变化，请刷新核对后重新输出。")
    summary = as_money(total, code)
    if d["output"] == "xlsx":
        return workbook(req, side, party, code, today, summary, lines)
    return Response(
        dict(
            count=int(bool(total["count"])),
            results=[dict(**scope, **summary)] if total["count"] else [],
            totals={code: summary} if total["count"] else {},
            date=today,
            direction=side,
            **scope,
            lines=lines,
            matched=as_money(matched, code),
            digest=checksum,
            page=page,
            limit=limit,
        )
    )


def workbook(req, side, party, code, today, summary, lines):
    en = req.query_params.get("lang") == "en"
    caption = f"{req.workspace.name} · {party} · {side} · {code} · {today}"

    def values():
        for row in lines:
            yield (
                row["invoice"],
                row["shipment__number"] or "",
                row["item"],
                row["due_on"],
                Decimal(row["amount"]),
                Decimal(row["paid"]),
                Decimal(row["balance"]),
            )

    columns = (
        ("Invoice" if en else "账单号", 24),
        ("Shipment" if en else "业务编号", 18),
        ("Item" if en else "项目", 24),
        ("Due" if en else "到期日", 16),
        ("Amount" if en else "金额", 20),
        ("Settled" if en else "已核销", 20),
        ("Open" if en else "未结", 20),
    )
    keys = ("count", *BUCKETS, "balance")
    titles = (
        ("Items", "Current", "1–30", "31–60", "61–90", "Over 90", "Outstanding")
        if en
        else (
            "笔数",
            "未逾期",
            "1–30 天",
            "31–60 天",
            "61–90 天",
            "超过 90 天",
            "未结合计",
        )
    )
    totals = tuple(summary[k] if k == "count" else Decimal(summary[k]) for k in keys)
    return export(
        f"Open-{side}-{code}-{today}",
        [
            ("Aging" if en else "账龄", caption, [(t, 22) for t in titles], [totals]),
            ("Open items" if en else "未结明细", caption, columns, values()),
        ],
    )


class Aging(Scoped, APIView):
    commercial_only = True

    @consistent_read
    def get(self, request):
        form = Scope(data=request.query_params)
        form.is_valid(raise_exception=True)
        d = form.validated_data
        if d["party"] and not d["currency"]:
            raise ValidationError("对账单必须指定币种。")
        if not d["party"] and (d["output"] or d["view"]):
            raise ValidationError("请先选择往来单位和币种。")
        today = timezone.localdate()
        return statement(request, d, today) if d["party"] else accounts(request, d, today)

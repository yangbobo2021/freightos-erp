# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Compare payer instructions, open charges and already recorded bank receipts."""

import re
import unicodedata
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers as s

from ..access import Conflict, record_event, revise
from ..billing.identity import key
from ..billing.views import bill_query
from ..boards.freight import ensure
from ..charge_sources import with_sources
from ..ledger import received, settle
from ..models import Charge, Remittance
from ..money import formatted
from ..records import text_input
from ..sales.presentation import checksum
from .invoice_data import customer
from .submissions import checked


def file_hints(a):
    if not a.text:
        return None
    text = unicodedata.normalize("NFKC", a.text).casefold()
    compact = " ".join(text.split())

    def present(v):
        return bool(re.search(r"(?<![a-z0-9])" + re.escape(key(v)) + r"(?![a-z0-9])", compact))

    amounts = {
        Decimal(m.replace(",", ""))
        for m in re.findall(
            r"(?<![0-9.,])(?:[0-9]{1,3}(?:,[0-9]{3}){1,5}|[0-9]{1,16})(?:\.[0-9]{1,3})?(?![0-9.,])",
            text,
        )
    }
    return dict(
        reference=present(a.reference),
        amount=a.amount in amounts,
        currency=present(a.currency),
        bills=[
            x.delivery.bill.reference for x in a.items.all() if present(x.delivery.bill.reference)
        ],
    )


def receipts(a, by_charge, expected):
    # Include equal payments against these bills irrespective of date and near-date
    # matches against other bills. Never recommend a deposit or a reversed transfer.
    near = (a.paid_on - timedelta(days=7), a.paid_on + timedelta(days=7))
    qs = (
        Remittance.objects.filter(
            workspace=a.workspace, direction="AR", party=a.portal.customer.name, currency=a.currency
        )
        .filter(
            Q(reference__iexact=a.reference)
            | Q(amount=a.amount, paid_on__range=near)
            | Q(amount=a.amount, allocations__charge_id__in=by_charge)
        )
        .select_related("funds_move", "client_advice", "conversion")
        .defer("client_advice__data", "client_advice__text")
        .prefetch_related("allocations")
        .distinct()
        .order_by("-paid_on", "-pk")
    )
    output = []
    for r in qs[:51]:
        grouped = defaultdict(Decimal)
        reversed_any = False
        for p in r.allocations.all():
            if p.reversed_reason:
                reversed_any = True
            else:
                grouped[by_charge.get(p.charge_id)] += p.amount
        same = key(a.reference) == key(r.reference)
        matched = (
            expected == grouped
            and not reversed_any
            and r.amount == a.amount
            and not hasattr(r, "funds_move")
            and not hasattr(r, "conversion")
        )
        taken = hasattr(r, "client_advice")
        output.append(
            dict(
                id=r.pk,
                number=r.number,
                version=r.version,
                paid_on=str(r.paid_on),
                reference=r.reference,
                amount=formatted(r.amount, a.currency),
                exact=matched,
                linked=taken,
                same_ref=same,
                can_link=matched and not taken,
                days=(r.paid_on - a.paid_on).days,
                cash=not hasattr(r, "funds_move"),
                reversed=reversed_any,
            )
        )
    output.sort(key=lambda x: (not x["same_ref"], not x["can_link"], abs(x["days"])))
    return output


def review(a):
    if a.size:
        checked(a)
    expected = {x.delivery.bill_id: x.amount for x in a.items.all()}
    bills = bill_query().filter(workspace=a.workspace).in_bulk(expected)
    blocks = set()
    per_bill = []
    by_charge = {}
    proposal = []

    def money(x):
        return formatted(x, a.currency)

    for line in a.items.all():
        release = line.delivery
        b = bills[release.bill_id]
        if (
            release.hidden_at
            or release.portal_id != a.portal_id
            or b.currency != a.currency
            or customer(b) != a.portal.customer
        ):
            blocks.add("scope")
        if b.state != "issued":
            blocks.add("hold")
        remaining = line.amount
        total = Decimal(0)
        for r in b.current_lines:
            c = r.charge
            if not r.reserved:
                blocks.add("invalid")
                continue
            by_charge[c.pk] = b.pk
            if c.state != "invoiced":
                continue
            due = c.amount - received(c)
            total += due
            if remaining > 0:
                paid = min(remaining, due)
                proposal.append(
                    dict(
                        charge=c.pk,
                        version=c.version,
                        number=c.number,
                        bill=b.pk,
                        invoice=b.reference,
                        job=r.shipment["number"],
                        item=r.item,
                        balance=money(due),
                        amount=money(paid),
                        after=money(due - paid),
                    )
                )
                remaining -= paid
        per_bill.append(
            dict(
                bill=b.pk,
                version=b.version,
                invoice=b.reference,
                amount=money(line.amount),
                observed=money(line.observed),
                balance=money(total),
            )
        )
        if remaining:
            blocks.add("balance")
    matches = receipts(a, by_charge, expected)
    if len(matches) > 50:
        blocks.add("many")
    if len(proposal) > 100:
        blocks.add("limit")
    if any(x["same_ref"] for x in matches):
        blocks.add("reference")
    links = (
        []
        if blocks.intersection(("scope", "invalid", "many"))
        else [x["id"] for x in matches if x["can_link"]]
    )
    result = dict(
        bills=per_bill,
        items=proposal if not blocks else [],
        matches=matches,
        links=links,
        blocks=sorted(blocks),
        findings=file_hints(a),
        checksum=a.checksum,
        version=a.version,
        duplicate_check=any(x["cash"] and not x["reversed"] for x in matches),
    )
    return {**result, "digest": checksum(result)}


def record(req, a, plan):
    ensure(not plan["blocks"], "请先核对现有流水与未结余额。")
    ref = text_input(req, "reference", 100)
    paid = s.DateField().run_validation(req.data.get("paid_on"))
    ensure(paid <= timezone.localdate(), "银行入账日不能晚于今天。")
    duplicate = plan["duplicate_check"]
    if duplicate or paid != a.paid_on or key(ref) != key(a.reference):
        plan["difference"] = text_input(req, "difference")
    if duplicate:
        ensure(req.data.get("distinct") is True, "请核实确为独立的另一笔收款。")
    ids = [x["charge"] for x in plan["items"]]
    charges = (
        with_sources(Charge.objects.filter(workspace=req.workspace), req.workspace)
        .prefetch_related("payments")
        .in_bulk(ids)
    )
    entries = [(charges[x["charge"]], Decimal(x["amount"])) for x in plan["items"]]
    return settle(req, entries, paid, ref, a.amount)


def decide(req, a):
    ensure(a.state == "pending", "付款通知已处理。")
    action = s.ChoiceField(choices=("posted", "linked", "returned")).run_validation(
        req.data.get("action")
    )
    note = text_input(req, "reply", 600, required=action == "returned")
    evidence = text_input(req, "evidence")
    receipt = None
    plan = {}
    if action != "returned":
        plan = review(a)
        if plan["digest"] != req.data.get("digest"):
            raise Conflict("账单余额、凭据或流水发生变化，请重新核对。")
        if action == "posted":
            receipt = record(req, a, plan)
        else:
            pk = s.IntegerField(min_value=1, max_value=2**63 - 1).run_validation(
                req.data.get("receipt")
            )
            ensure(pk in plan["links"], "请选择分配完全相符、未冲回和未绑定的收款。")
            receipt = Remittance.objects.get(workspace=req.workspace, pk=pk)
            if key(receipt.reference) != key(a.reference) or a.paid_on != receipt.paid_on:
                plan["difference"] = text_input(req, "difference")
    revise(
        a,
        state=action,
        decision=timezone.now(),
        reviewer=req.member,
        reply=note,
        evidence=evidence,
        assessment=plan,
        remittance=receipt,
    )
    record_event(
        req,
        a,
        "advice_" + action,
        receipt=a.remittance_id,
        assessment=plan.get("digest"),
        evidence=evidence,
    )
    if receipt:
        record_event(req, receipt, "receipt_advice", notice=a.number, action_taken=action)

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Limit exposure belongs to the contracting customer, independently of the bill-to text."""

from collections import defaultdict
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..models import Charge, Payment
from ..money import formatted
from ..totals import fixed_totals
from .models import CreditControl as Rule

GATES = ("booking", "release")
ZERO = Decimal("0")


def charges(ws, customers):
    customers = list(customers)
    q = Charge.objects.filter(
        workspace=ws, direction="AR", state__in=("invoiced", "estimated")
    ).filter(Q(shipment__customer_id__in=customers) | Q(service_customer_id__in=customers))
    paid = fixed_totals(
        Payment.objects.filter(workspace=ws, charge__in=q, reversed_reason=""),
        "charge_id",
        "amount",
    )
    grouped = defaultdict(list)
    for c in (
        q.order_by("due_on", "id")
        .values(
            "id",
            "currency",
            "shipment_id",
            "shipment__customer_id",
            "service_customer_id",
            "shipment__number",
            "number",
            "party",
            "state",
            "amount",
            "due_on",
            "invoice",
            "item",
        )
        .iterator(chunk_size=400)
    ):
        due = c["amount"] - paid.get(c["id"], (ZERO,))[0]
        if due > 0:
            grouped[(c["shipment__customer_id"] or c["service_customer_id"], c["currency"])].append(
                {**c, "due": due}
            )
    return grouped


def amount_view(c):
    return dict(
        id=c["id"],
        number=c["number"],
        party=c["party"],
        job=c["shipment__number"] or "",
        shipment=c["shipment_id"],
        item=c["item"],
        state=c["state"],
        invoice=c["invoice"],
        due_on=c["due_on"],
        amount=formatted(c["due"], c["currency"]),
    )


def measure(entries, code, rule=None, job=None):
    day = timezone.localdate()
    billed = estimate = late = arrears = ticket = ZERO
    oldest = 0
    grace = rule.grace_days if rule else 0
    for c in entries:
        due = c["due"]
        if job and c["shipment_id"] == job.pk:
            ticket += due
        if c["state"] == "estimated":
            estimate += due
            continue
        billed += due
        age = (day - c["due_on"]).days
        if age > 0:
            late += due
            oldest = max(oldest, age)
        if age > grace:
            arrears += due
    used = billed + (estimate if not rule or rule.include_estimates else ZERO)
    issues = []
    if not rule:
        issues.append("uncovered")
    else:
        if rule.kind == "hold":
            issues.append("hold")
        if rule.expires and rule.expires < day:
            issues.append("expired")
        if used > rule.ceiling:
            issues.append("limit")
        if arrears:
            issues.append("arrears")
    return dict(
        currency=code,
        policy=rule.pk if rule else None,
        number=rule.number if rule else "",
        reasons=issues,
        oldest=oldest,
        count=len(entries),
        limit=formatted(rule.ceiling, code) if rule else None,
        free=formatted(rule.ceiling - used, code) if rule else None,
        grace_days=grace,
        include_estimates=rule.include_estimates if rule else True,
        **{
            k: formatted(v, code)
            for k, v in dict(
                open=billed,
                estimated=estimate,
                overdue=late,
                blocked=arrears,
                used=used,
                job=ticket,
            ).items()
        },
    )


def covered(sample, now):
    return (
        bool(sample)
        and sample["policy"] == now["policy"]
        and all(
            Decimal(now[k]) <= Decimal(sample[k]) for k in ("used", "blocked", "overdue", "job")
        )
        and set(now["reasons"]) <= set(sample["reasons"])
    )


def evaluate(ws, jobs):
    jobs = {j.pk: j for j in jobs}
    result = {j.pk: dict(booking=[], release=[]) for j in jobs.values()}
    ids = {j.customer_id for j in jobs.values()}
    active = Rule.objects.filter(workspace=ws, customer_id__in=ids, state="active")
    facilities = {(r.customer_id, r.currency): r for r in active.filter(shipment=None)}
    managed = {k[0] for k in facilities}
    if not managed:
        return result
    exemptions = {
        (r.shipment_id, r.currency, r.gate): r
        for r in active.filter(
            shipment_id__in=jobs.keys(), expires__gte=timezone.localdate(), previous__state="active"
        )
    }
    items = charges(ws, managed)
    by_customer = defaultdict(set)
    for key, code in set(facilities) | set(items):
        by_customer[key].add(code)
    for j in jobs.values():
        client = j.customer_id
        if client not in managed:
            continue
        for code in sorted(by_customer[client]):
            key = (client, code)
            line = measure(items[key], code, facilities.get(key), j)
            for gate in GATES:
                approval = exemptions.get((j.pk, code, gate))
                override = bool(approval and covered(approval.decision_basis, line))
                result[j.pk][gate].append(
                    dict(
                        **line,
                        approval=approval.number if override else "",
                        stopped=bool(line["reasons"] and not override),
                    )
                )
    return result


def stopped(state, gate):
    return any(r["stopped"] for r in state[gate])


def guard(ws, jobs, gate):
    states = evaluate(ws, jobs)
    if any(stopped(state, gate) for state in states.values()):
        raise ValidationError("客户信用条件待财务复核，请从单票查看限制并联系财务。")

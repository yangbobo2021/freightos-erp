# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Resolve a promise against bank receipts scoped to its original charges and payment window."""

import json
from collections import defaultdict
from decimal import Decimal
from hashlib import sha256

from django.db.models import Max, Q
from django.utils import timezone

from ..access import FINANCE
from ..charge_sources import origin, with_sources
from ..ledger import received
from ..models import Charge, Payment
from ..money import formatted
from .models import CollectionAction as Action

ZERO = Decimal(0)
ACTIVE = ("expected", "part", "missed", "reconcile")
VERSION = "collection/1"


def open_items(ws, side="AR", **scope):
    query = Charge.objects.filter(workspace=ws, direction=side, state="invoiced", **scope)
    for c in (
        with_sources(query, ws)
        .prefetch_related("payments")
        .order_by("due_on", "id")
        .iterator(chunk_size=300)
    ):
        link = origin(c) or {}
        yield c, c.amount - received(c), bool(link.get("held"))


def balances(ws, **scope):
    today = timezone.localdate()
    groups = defaultdict(list)
    for c, total, hold in open_items(ws, **scope):
        if total <= 0:
            continue
        bill = next(iter(c.current_bill), None)
        groups[(c.party, c.currency)].append(
            dict(
                id=c.pk,
                version=c.version,
                number=c.number,
                item=c.item,
                due_on=str(c.due_on),
                days=(today - c.due_on).days,
                shipment=c.shipment_id,
                job=c.shipment.number if c.shipment_id else "",
                invoice=c.invoice,
                bill=bill.bill_id if bill else None,
                bill_version=bill.bill.version if bill else None,
                link=("/bills/" + str(bill.bill_id)) if bill else "/charges/" + str(c.pk),
                amount=formatted(total, c.currency),
                held=hold,
                collectible=today > c.due_on and not hold,
            )
        )
    return groups


def receipts(ws, actions):
    promises = [a for a in actions if a.kind == "promise"]
    ids = {pk for a in promises for pk in a.snapshot["ids"]}
    result = defaultdict(list)
    if not ids:
        return result
    floor = min(a.start_after for a in promises)
    # Query in chunks for very large company ledgers.
    ordered = sorted(ids)
    for start in range(0, len(ordered), 500):
        payments = (
            Payment.objects.filter(
                workspace=ws,
                pk__gt=floor,
                charge_id__in=ordered[start : start + 500],
            )
            .exclude(remittance__funds_move__kind="offset")
            .select_related("remittance")
            .order_by("paid_on", "id")
        )
        for p in payments:
            result[p.charge_id].append(p)
    return result


def result(a, items, bank):
    if not a:
        return None
    amount = a.promised
    day = timezone.localdate()
    valid = on_time = ZERO
    proofs = []
    for pk in a.snapshot["ids"]:
        for p in bank[pk]:
            if (
                p.pk <= a.start_after
                or (a.stop_at is not None and p.pk > a.stop_at)
                or p.paid_on < a.occurred_on
            ):
                continue
            if not p.reversed_reason:
                valid += p.amount
                if p.paid_on <= a.pay_by:
                    on_time += p.amount
            proofs.append(
                dict(
                    id=p.pk,
                    remittance=p.remittance_id,
                    number=p.remittance.number if p.remittance_id else p.reference,
                    amount=formatted(p.amount, a.currency),
                    paid_on=str(p.paid_on),
                    reversed=bool(p.reversed_reason),
                )
            )
    due = max(amount - valid, ZERO)
    lines = {x["id"]: x for x in items}
    still_open = sum(
        (
            Decimal(lines[pk]["amount"])
            for pk in a.snapshot["ids"]
            if pk in lines and not lines[pk]["held"]
        ),
        ZERO,
    )
    if a.released:
        state = "released"
    elif on_time >= amount:
        state = "kept"
    elif valid >= amount:
        state = "late"
    elif a.stop_at is not None:
        state = "reopened"
    elif still_open < due:
        state = "reconcile"
    elif a.pay_by < day:
        state = "missed"
    else:
        state = "part" if valid else "expected"
    return dict(
        id=a.pk,
        number=a.number,
        day=str(a.occurred_on),
        by=str(a.pay_by),
        amount=formatted(amount, a.currency),
        paid=formatted(min(valid, amount), a.currency),
        on_time=formatted(min(on_time, amount), a.currency),
        remaining=formatted(due, a.currency),
        state=state,
        receipts=sorted(proofs, key=lambda p: (p["paid_on"], p["id"])),
    )


def draft(party, code, items, ws):
    by_invoice = defaultdict(Decimal)
    for row in items:
        if row["collectible"]:
            by_invoice[(row["due_on"], row["invoice"])] += Decimal(row["amount"])
    if not by_invoice:
        return None
    lines = "\n".join(
        f"{ref} · {due} · {code} {formatted(value, code)}"
        for (due, ref), value in sorted(by_invoice.items())
    )
    total = code + " " + formatted(sum(by_invoice.values()), code)
    today = timezone.localdate()
    return dict(
        zh=f"{party} 团队，您好！\n\n截至 {today}，以下到期账款合计 {total} 尚待核对。请确认预计付款日。如已支付，请提供相应付款日期及流水参考号。\n\n账单号 · 到期日 · 未结金额\n{lines}\n\n如有差异请告知对应项目。谢谢！\n{ws.name}",
        en=f"Dear {party},\n\nAs of {today}, the items below show a total outstanding of {total}. Please confirm the expected payment date or share the date and reference of any completed transfers.\n\nInvoice · Due date · Open amount\n{lines}\n\nPlease identify any disputed items so we can reconcile them.\n{ws.name}",
    )


def next_action(*, late, held, oldest, owner_active, promise, scheduled):
    day = timezone.localdate()
    state = promise["state"] if promise else ""
    # The ordered checks double as an explanation for the receiving operator.
    if not owner_active:
        return "assign"
    if state == "reconcile":
        return "reconcile"
    if state == "missed":
        return "escalate"
    if state in ("expected", "part"):
        return "wait"
    if not late:
        return "reconcile" if held else "monitor"
    if scheduled and scheduled > day:
        return "wait"
    if oldest > 60:
        return "escalate"
    return "contact"


def status(ws, party, code, items, last, commit, bank, detail=False):
    day = timezone.localdate()

    def total(where):
        return sum((Decimal(x["amount"]) for x in items if where(x)), ZERO)

    amount = total(lambda x: True)
    late = total(lambda x: x["collectible"])
    held = total(lambda x: x["held"])
    overdue = total(lambda x: x["days"] > 0)
    oldest = max((x["days"] for x in items if x["collectible"]), default=0)
    promise = result(commit, items, bank)
    action = last and last.kind != "close"
    active = not action or last.owner.active and last.owner.role in FINANCE
    follow = last.next_on if action else None
    if promise and promise["state"] in ACTIVE:
        follow = min([v for v in (follow, commit.pay_by) if v])
    elif promise and last == commit:
        # A fulfilled commitment should not defer separate unpaid invoices.
        follow = None
    plan = next_action(
        late=late, held=held, oldest=oldest, owner_active=active, promise=promise, scheduled=follow
    )
    if not amount and plan not in ("reconcile", "assign"):
        plan = "close" if action else "done"
    due = bool(follow and follow <= day)
    if promise and promise["state"] in ("expected", "part") and follow == commit.pay_by:
        due = follow < day
    advice = dict(
        version=VERSION,
        action=plan,
        date=str(day),
        days=oldest,
        count=sum(1 for x in items if x["collectible"]),
        reason=promise["state"]
        if promise and promise["state"] in ACTIVE
        else "inactive"
        if not active
        else "hold"
        if held and not late
        else "aged"
        if oldest > 60
        else "due"
        if late
        else "zero"
        if not amount
        else "early",
    )
    rank = (
        0
        if plan in ("assign", "escalate")
        else 1
        if plan == "reconcile" or due
        else 2
        if plan in ("contact", "close")
        else 3
    )
    record = dict(
        party=party,
        currency=code,
        count=len(items),
        balance=formatted(amount, code),
        held=formatted(held, code),
        overdue=formatted(overdue, code),
        collectible=formatted(late, code),
        current=formatted(amount - overdue, code),
        days=oldest,
        owner=last.owner_id if action else None,
        owner_name=last.owner.user.username if action else "",
        follow_on=str(follow) if follow else None,
        due=due,
        advice=advice,
        rank=rank,
        promise={k: v for k, v in promise.items() if k != "receipts"} if promise else None,
        last=last.pk if last else None,
    )
    if detail:
        record.update(items=items, promise=promise, office=ws.name)
        record["digest"] = sha256(
            json.dumps(record, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()
        record["draft"] = draft(party, code, items, ws) if plan in ("contact", "escalate") else None
    return record


def lookup(ws, party, currency):
    fields = dict(party=party, currency=currency)
    lines = balances(ws, **fields)[(party, currency)]
    actions = list(
        Action.objects.filter(workspace=ws, **fields)
        .select_related("actor__user", "owner__user")
        .order_by("-id")
    )
    commit = next((a for a in actions if a.kind == "promise" and a.stop_at is None), None)
    bank = receipts(ws, actions)
    card = status(ws, party, currency, lines, actions[0] if actions else None, commit, bank, True)
    return card, actions, bank


def account_sources(ws, **filters):
    ledger = balances(ws, **filters)
    q = Action.objects.filter(workspace=ws, **filters)
    recent = q.order_by().values("party", "currency").annotate(latest=Max("id")).values("latest")
    actions = (
        q.filter(Q(pk__in=recent) | Q(kind="promise", stop_at=None))
        .select_related("owner__user")
        .order_by("-pk")
    )
    last = {}
    current = {}
    for a in actions:
        k = (a.party, a.currency)
        last.setdefault(k, a)
        if a.kind == "promise":
            current[k] = a
    bank = receipts(ws, current.values())
    for party, code in set(ledger) | set(last):
        k = (party, code)
        rows = ledger[k]
        obj = status(ws, party, code, rows, last.get(k), current.get(k), bank)
        yield obj, rows, last.get(k)


def all_accounts(ws, **filters):
    return sorted(
        (card for card, _, _ in account_sources(ws, **filters)),
        key=lambda r: (r["rank"], r["follow_on"] or "9999", -r["days"], r["party"], r["currency"]),
    )

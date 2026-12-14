# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reconcile at supplier level, so one grouped invoice and separate service bills both fit."""

from collections import Counter, defaultdict
from decimal import Decimal

from django.db.models import Prefetch

from ..billing.identity import key
from ..billing.models import BillLine
from ..boards.freight import amount_text as fmt
from ..ledger import received
from ..models import Charge, Stage
from ..money import formatted
from .models import Draw, ProcurementCheck, ProcurementLine

ZERO = Decimal(0)
STATUS = {
    "released": "已退还|Released",
    "unlinked": "待核对|Unmatched",
    "estimated": "预估待开|Estimated",
    "partial": "部分开账|Partial",
    "issued": "已齐账|Billed",
    "held": "账单待复核|Review bill",
    "reversed": "含冲销或作废|Reversed",
}


def terms(d):
    snap = d.basis["allocation"]
    if "lines" in snap:
        return snap["lines"], snap["cargo"]
    # The initial carrier planner kept the full rating on the signed plan only.
    row = next(r for r in d.plan.proposal["rows"] if r["id"] == d.shipment_id)
    selected = next(o for o in row["options"] if o["id"] == d.quota_id)
    return selected["lines"], [row["quantity"], row["weight"], row["volume"]]


def groups(draw):
    lines, cargo = terms(draw)
    parties = {}
    job = draw.shipment
    changed = cargo != [job.quantity, fmt(job.weight), fmt(job.volume)]
    for pos, item in enumerate(lines, 1):
        if not Decimal(item["buy"]):
            continue
        party = item["party"]
        group = parties.setdefault(
            key(party), dict(slot=pos, party=party, lines=[], changed=changed)
        )
        group["lines"].append(item)
    for g in parties.values():
        code = draw.plan.currency
        expected = sum(Decimal(line["buy"]) for line in g["lines"])
        yield dict(g, currency=code, expected=formatted(expected, code))


def bill_lines(ws, prefix=""):
    return Prefetch(
        prefix + "bill_lines",
        queryset=BillLine.objects.filter(
            workspace=ws, reserved=True, bill__workspace=ws
        ).select_related("bill"),
        to_attr="live_bills",
    )


def payable(c):
    code = c.currency
    paid = received(c)
    document = None
    if c.live_bills:
        line = c.live_bills[0]
        bill = line.bill
        document = dict(
            id=bill.pk,
            number=bill.number,
            version=bill.version,
            reference=bill.reference,
            state=bill.state,
            edition=line.edition,
            amount=formatted(line.amount, code),
            tax=formatted(line.tax, code),
        )
    return dict(
        id=c.pk,
        number=c.number,
        version=c.version,
        state=c.state,
        party=c.party,
        item=c.item,
        currency=code,
        amount=formatted(c.amount, code),
        paid=formatted(paid, code),
        outstanding=formatted(c.amount - paid, code)
        if c.state == "invoiced"
        else formatted(0, code),
        invoice=c.invoice,
        bill=document,
    )


def related(ws, jobs):
    lines = Prefetch(
        "contract_costs",
        queryset=ProcurementLine.objects.filter(workspace=ws, active=True)
        .select_related("decision__draw")
        .only("charge_id", "decision_id", "decision__draw_id", "decision__draw__number"),
        to_attr="claimed",
    )
    query = (
        Charge.objects.filter(
            workspace=ws,
            shipment_id__in=jobs,
            direction="AP",
            pass_through=False,
            opening_balance__isnull=True,
        )
        .prefetch_related(bill_lines(ws), "payments", lines)
        .order_by("pk")
    )
    by_job = defaultdict(list)
    for c in query.iterator(chunk_size=250):
        entry = payable(c)
        entry["claim"] = c.claimed[0].decision.draw.number if c.claimed else None
        by_job[c.shipment_id].append(entry)
    return by_job


def history(ws, draws):
    checks = (
        ProcurementCheck.objects.filter(workspace=ws, draw_id__in=draws)
        .select_related("actor__user", "removed_by__user")
        .prefetch_related("lines")
        .order_by("-revision")
    )
    by_group = defaultdict(list)
    for check in checks.iterator(chunk_size=250):
        by_group[check.draw_id, check.slot].append(check)
    return by_group


def review(check):
    return dict(
        id=check.pk,
        version=check.version,
        revision=check.revision,
        active=check.active,
        actor=check.actor.user.username,
        at=check.created_at.isoformat(),
        evidence=check.evidence,
        added=check.added,
        original=check.original,
        removed=check.removed_at.isoformat() if check.removed_at else None,
        reason=check.reason,
        removed_by=check.removed_by.user.username if check.removed_by_id else "",
    )


def summary(state, g, original, rows):
    code = g["currency"]
    billed = [r for r in rows if r["state"] in ("paid", "invoiced")]
    estimates = [r for r in rows if r["state"] == "estimated"]
    if state == "released":
        status = "released"
    elif not rows:
        status = "unlinked"
    elif any(r["state"] == "void" for r in rows):
        status = "reversed"
    elif any(r["bill"] and r["bill"]["state"] in ("adjusting", "held") for r in rows):
        status = "held"
    elif not billed:
        status = "estimated"
    elif estimates:
        status = "partial"
    else:
        status = "issued"

    def total(items, name="amount"):
        if items:
            return formatted(sum(Decimal(r[name]) for r in items), code)

    actual = total(billed)
    return dict(
        status=status,
        linked=total(original),
        waiting=total(estimates),
        actual=actual,
        paid=total(billed, "paid"),
        outstanding=total(billed, "outstanding"),
        variance=formatted(Decimal(actual) - Decimal(g["expected"]), code)
        if status == "issued"
        else None,
    )


def hints(g, candidates):
    expected = defaultdict(Decimal)
    for line in g["lines"]:
        expected[key(line["item"])] += Decimal(line["buy"])
    counts = Counter(key(c["item"]) for c in candidates)
    likely = []
    for c in candidates:
        item = key(c["item"])
        c["item_match"] = item in expected
        c["total_match"] = Decimal(c["amount"]) == Decimal(g["expected"])
        c["exact"] = c["item_match"] and Decimal(c["amount"]) == expected[item]
        if c["exact"]:
            likely.append(c["id"])
    if not candidates:
        return "missing", []
    if (
        len(likely) == len(expected)
        and all(counts[k] == 1 for k in expected)
        and not any(c["total_match"] and c["id"] not in likely for c in candidates)
    ):
        return "exact", likely
    if any(counts[k] > 1 for k in expected) or sum(c["total_match"] for c in candidates) > 1:
        return "ambiguous", []
    return "review", []


def reconcile(d, g, charges, checks):
    current = next((c for c in checks if c.active), None)
    ids = {line.charge_id for line in current.lines.all()} if current else set()
    chosen = [c for c in charges if c["id"] in ids]
    active = [c for c in charges if c["state"] != "void"]
    same = [c for c in active if key(c["party"]) == key(g["party"])]
    choices = [dict(c) for c in same if c["currency"] == g["currency"] and not c["claim"]]
    others = [c for c in active if c not in choices and c["id"] not in ids]
    source = current.original if current else []
    fact = summary(d.state, g, source, chosen)
    match, suggested = hints(g, choices)
    job = d.shipment
    open_draw = d.state != "released" and job.stage != Stage.CANCELLED
    estimate = (
        open_draw
        and not same
        and not current
        and not g["changed"]
        and job.stage not in (Stage.DRAFT, *Stage.concluded())
    )
    return dict(
        g,
        draw=d.pk,
        draw_number=d.number,
        version=d.version,
        state=d.state,
        shipment=job.pk,
        number=job.number,
        stage=job.stage,
        shipment_version=job.version,
        customer=job.customer_name,
        carrier=d.quota.pool.carrier,
        original=source,
        checked=chosen,
        history=[review(r) for r in checks],
        linked=current.pk if current else None,
        summary=fact,
        label=STATUS[fact["status"]].split("|"),
        available=open_draw and not current,
        allow_estimate=estimate,
        candidates=choices if not current else [],
        other=others if not current else [],
        suggestion=match if not current else "linked",
        suggested=suggested if not current else [],
    )


def rows(plan):
    entries = list(
        plan.draws.filter(workspace=plan.workspace)
        .select_related("shipment", "quota__pool")
        .order_by("pk")
    )
    charges = related(plan.workspace, [d.shipment_id for d in entries])
    checks = history(plan.workspace, [d.pk for d in entries])
    for d in entries:
        for g in groups(d):
            yield reconcile(d, g, charges[d.shipment_id], checks[d.pk, g["slot"]])


def with_checks(ws, query):
    lines = (
        ProcurementLine.objects.filter(workspace=ws, active=True, charge__workspace=ws)
        .select_related("charge")
        .prefetch_related("charge__payments", bill_lines(ws, "charge__"))
        .order_by("charge_id")
    )
    checks = ProcurementCheck.objects.filter(workspace=ws, active=True).prefetch_related(
        Prefetch("lines", queryset=lines, to_attr="active_lines")
    )
    return (
        query.select_related("shipment", "plan")
        .defer("plan__proposal", "plan__summary")
        .prefetch_related(
            Prefetch("cost_checks", queryset=checks.defer("basis"), to_attr="linked_costs")
        )
        .order_by("-pk")
    )


def snapshot(draw):
    linked = {c.slot: c for c in draw.linked_costs}
    for g in groups(draw):
        check = linked.get(g["slot"])
        rows = [payable(line.charge) for line in check.active_lines] if check else []
        fact = summary(draw.state, g, check.original if check else [], rows)
        yield g, rows, fact


def alerts(ws, job):
    draws = Draw.objects.filter(workspace=ws, plan__workspace=ws, shipment=job)
    for d in with_checks(ws, draws):
        for g, rows, fact in snapshot(d):
            if fact["status"] == "released" and not any(r["state"] != "void" for r in rows):
                continue
            if fact["status"] == "issued" and not Decimal(fact["variance"]) and not g["changed"]:
                continue
            yield dict(
                name=d.plan.number,
                to=f"/work/capacity-plans/{d.plan_id}",
                draw=d.number,
                party=g["party"],
                currency=g["currency"],
                expected=g["expected"],
                changed=g["changed"],
                actual=fact["actual"],
                variance=fact["variance"],
                status=fact["status"],
                label=STATUS[fact["status"]].split("|"),
            )

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Rank likely accruals, then assign the whole invoice without reusing a charge."""

import re
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation

from django.db.models import Count, Q
from rapidfuzz.fuzz import ratio

from ..billing.identity import key
from ..models import Charge, Shipment, Stage
from ..money import formatted
from .models import SupplierLink

CAP = 3500
NAMES = {
    "提货": "pickup",
    "提货费": "pickup",
    "送货费": "delivery",
    "派送费": "delivery",
    "报关费": "customs",
    "海运费": "ocean freight",
    "空运费": "air freight",
    "码头操作费": "thc",
    "terminal handling": "thc",
    "燃油附加费": "fuel surcharge",
    "文件费": "documentation",
    "单证费": "documentation",
    "仓储费": "storage",
}


def normalize(item):
    label = re.sub(r"\s+(charges?|fees?)$", "", key(item))
    return NAMES.get(label, label)


def canonical(ref):
    return re.sub(r"[^a-z0-9\u3400-\u9fff]", "", key(ref))


def history(workspace):
    return (
        SupplierLink.objects.filter(
            workspace=workspace, bill__state="issued", bill__approved_at__isnull=False
        )
        .exclude(bill__credits__state__in=("approved", "pending"))
        .order_by("-bill__approved_at", "-pk")
    )


def memory(workspace):
    votes = defaultdict(Counter)
    reviewed = history(workspace).values_list("bill__party", "checked", "assignments")[:600]
    for party, doc, assignments in reviewed.iterator(chunk_size=10):
        for row, link in zip(doc["lines"], assignments, strict=True):
            if row["item"] and "allocation" not in link:
                votes[(key(party), normalize(row["item"]))][normalize(link["item"])] += 1
    return votes


def amount(v):
    try:
        if len(str(v)) <= 18 and re.fullmatch(r"\d+(?:\.\d{1,3})?", str(v)):
            x = Decimal(v)
            return x if x > 0 else None
    except InvalidOperation:
        pass
    return None


def features(c):
    s = c.shipment
    refs = {
        "charge": c.number,
        "job": s.number,
        "house": s.hbl,
        "order": s.reference,
        "booking": s.booking,
    }
    if s.consol_id:
        refs["master"] = s.consol.mbl
        refs["consol"] = s.consol.number
    return {
        "id": c.id,
        "number": c.number,
        "version": c.version,
        "estimate": formatted(c.amount, c.currency),
        "party": c.party,
        "item": c.item,
        "currency": c.currency,
        "job": s.number,
        "house": s.hbl,
        "master": refs.get("master", ""),
        "consol": refs.get("consol", ""),
        "group_id": s.consol_id,
        "keys": {canonical(v): k for k, v in reversed(refs.items()) if v},
        "label": normalize(c.item),
        "account": key(c.party),
        "value": c.amount,
    }


def pool(workspace, doc):
    q = (
        Charge.objects.filter(
            workspace=workspace,
            state="estimated",
            direction="AP",
            shipment_id__isnull=False,
            pass_through=False,
        )
        .exclude(shipment__stage__in=(Stage.CANCELLED, Stage.CLOSED))
        .exclude(bill_lines__reserved=True)
    )
    if doc["currency"]:
        q = q.filter(currency=doc["currency"])
    if doc["vendor"] and q.count() > CAP:
        ids = [x["ref"] for x in doc["lines"] if x["ref"]]
        q = q.filter(
            Q(party__iexact=doc["vendor"])
            | Q(number__in=ids)
            | Q(shipment__number__in=ids)
            | Q(shipment__hbl__in=ids)
            | Q(shipment__reference__in=ids)
            | Q(shipment__consol__mbl__in=ids)
            | Q(shipment__consol__number__in=ids)
            | Q(shipment__booking__in=ids)
        )
    fees = q.select_related("shipment__consol").order_by("-id")[: CAP + 1]
    return [features(c) for c in fees]


def evaluate(item, vendor, currency, pool, learned):
    ref = canonical(item["ref"])
    value = amount(item["amount"])
    label = normalize(item["item"])
    owner = key(vendor)
    ranks = []
    for c in pool:
        anchor = c["keys"].get(ref) if ref else ""
        party = owner == c["account"] and bool(owner)
        same = currency == c["currency"]
        if not anchor and not party and (not value or c["value"] != value):
            continue
        price = value and value == c["value"]
        item_match = round(ratio(label, c["label"])) if label else 0
        used = learned.get((c["account"], label), Counter())
        evidence = used[c["label"]] if used else 0
        confirmed = evidence and evidence == sum(used.values())
        score = 0
        factors = []
        if anchor:
            score += 55 if anchor in ("charge", "job", "house") else 43
            factors.append(anchor)
        if party:
            score += 18
            factors.append("party")
        if price:
            score += 15
            factors.append("amount")
        if item_match >= 60:
            score += round(12 * item_match / 100)
            factors.append("item")
        if confirmed:
            score += min(18, 10 + 2 * evidence)
            factors.append("history")
        if not (anchor or party or item_match >= 75 or confirmed):
            continue
        if not anchor and not (price or confirmed or item_match >= 60):
            continue
        variance = formatted(value - c["value"], c["currency"]) if value else None
        auto = bool(
            party
            and vendor == c["party"]
            and same
            and value
            and ((anchor and score >= 70) or (not ref and price and confirmed and item_match >= 70))
        )
        ranks.append((score, c, factors, variance, auto, evidence))
    ranks.sort(key=lambda x: (-x[0], x[1]["id"]))
    candidates = []
    for score, c, factors, variance, auto, count in ranks[:8]:
        clean = {k: v for k, v in c.items() if k not in ("keys", "label", "account", "value")}
        candidates.append(
            {
                **clean,
                "weight": score,
                "factors": factors,
                "variance": variance,
                "eligible": auto,
                "history": count,
            }
        )
    return candidates


def assign(rows):
    from ortools.graph.python import min_cost_flow

    # One optional path to a charge per incoming row, with a zero-value abstention arc.
    flow = min_cost_flow.SimpleMinCostFlow()
    sink = len(rows) + 1
    refs = {}
    arcs = {}
    for i, rank in enumerate(rows):
        node = i + 1
        flow.add_arc_with_capacity_and_unit_cost(0, node, 1, 0)
        flow.add_arc_with_capacity_and_unit_cost(node, sink, 1, 0)
        for v in rank:
            if not v["eligible"]:
                continue
            target = refs.setdefault(v["id"], sink + 1 + len(refs))
            arc = flow.add_arc_with_capacity_and_unit_cost(node, target, 1, -v["weight"])
            arcs[arc] = (i, v)
    for node in refs.values():
        flow.add_arc_with_capacity_and_unit_cost(node, sink, 1, 0)
    flow.set_node_supply(0, len(rows))
    flow.set_node_supply(sink, -len(rows))
    if flow.solve() != flow.OPTIMAL:
        return {}
    return {i: v for arc, (i, v) in arcs.items() if flow.flow(arc)}


def recommend(ws, doc):
    if not doc["lines"]:
        return {"rows": [], "limited": False}
    fees = pool(ws, doc)
    learned = memory(ws)
    limited = len(fees) > CAP
    ranked = [
        evaluate(row, doc["vendor"], doc["currency"], fees[:CAP], learned) for row in doc["lines"]
    ]
    result = resolve(ranked, limited)
    warn_master(ws, doc, fees[:CAP], result["rows"])
    return result


def warn_master(ws, doc, fees, rows):
    """Do not attach an entire master invoice to whichever house happens to score first."""
    refs = {canonical(line["ref"]) for line in doc["lines"]} - {""}
    groups = defaultdict(dict)
    for c in fees:
        if not c["group_id"]:
            continue
        for ref in (canonical(c["master"]), canonical(c["consol"])):
            if ref in refs:
                groups[ref][c["group_id"]] = c
    if not groups:
        return
    counts = dict(
        Shipment.objects.filter(
            workspace=ws, consol_id__in={i for matches in groups.values() for i in matches}
        )
        .exclude(stage=Stage.CANCELLED)
        .values("consol_id")
        .annotate(n=Count("pk"))
        .values_list("consol_id", "n")
    )
    for line, row in zip(doc["lines"], rows, strict=True):
        matches = groups.get(canonical(line["ref"]))
        if not matches:
            continue
        if len(matches) > 1:
            row.update(proposed=None, reason="ambiguous")
            continue
        pk, c = next(iter(matches.items()))
        if counts.get(pk, 0) > 1:
            row.update(
                proposed=None,
                reason="master",
                share=dict(consol=c["consol"], master=c["master"], jobs=counts[pk]),
            )


def resolve(ranked, limited=False):
    optimum = assign(ranked)
    result = []
    for index, options in enumerate(ranked):
        chosen = optimum.get(index)
        reason = "insufficient" if options else "no_match"
        proposal = None
        if chosen:
            if limited:
                reason = "limited"
            elif any(
                other["id"] != chosen["id"] and other["weight"] >= chosen["weight"] - 6
                for other in options
            ):
                reason = "ambiguous"
            elif any(
                other["id"] == chosen["id"]
                and other["weight"] >= chosen["weight"] - 6
                and other["eligible"]
                for j, others in enumerate(ranked)
                if j != index
                for other in others
            ):
                reason = "collision"
            else:
                reason = (
                    "variance" if chosen["variance"] and Decimal(chosen["variance"]) else "matched"
                )
                proposal = chosen["id"]
        elif any(v["eligible"] for v in options):
            reason = "collision"
        result.append({"proposed": proposal, "reason": reason, "options": options})
    return {"rows": result, "limited": limited}

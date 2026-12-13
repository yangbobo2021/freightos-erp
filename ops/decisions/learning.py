# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Customer-specific evidence. Inferred objectives never become new training labels."""

from collections import Counter
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import OuterRef, Subquery
from django.utils import timezone

from ..access import LEADS, SALES
from ..models import Brief, DecisionReview, Milestone, Stage
from ..pricing import totals

WINDOW = 180
LIMIT = 20
MINIMUM = 2
THRESHOLD = 70


def comparable(p, q):
    option = next((v for v in p.brief.get("offers", []) if v["key"] == p.action), None)
    if not option or not option["recommended"] or option["carrier"] != q.carrier:
        return False
    price = totals(q)
    return set(price) == {option["currency"]} and all(
        Decimal(price[option["currency"]][key]) == Decimal(option[key]) for key in ("buy", "sell")
    )


def assess_case(p):
    q = p.quote
    job = getattr(q, "shipment", None)
    if (
        q.state in ("void", "rejected")
        or p.outcome == "change"
        or p.grade in ("partial", "missed")
        or not comparable(p, q)
        or q.customer_id != p.customer_id
        or (
            job
            and (job.stage == Stage.CANCELLED or job.consol_id and job.consol.carrier != q.carrier)
        )
    ):
        return "excluded"
    target = q.timing.get("requested")
    if job and q.state == "won" and q.accepted_at and target:
        deadline = date.fromisoformat(target)
        if p.arrival:
            return "met" if p.arrival <= deadline else "late"
        if deadline < timezone.localdate():
            return "excluded"
    if p.outcome == "useful":
        return "confirmed"
    return "excluded"


def preference(customer, fields, policies, actor, subject):
    if not (customer and actor.role in SALES and fields.get("mode") and fields.get("equipment")):
        return None
    w = customer.workspace
    latest = DecisionReview.objects.filter(workspace=w, plan=OuterRef("pk")).order_by("-pk")
    actual = Milestone.objects.filter(
        workspace=w,
        shipment=OuterRef("quote__shipment__pk"),
        stage=Stage.ARRIVED,
        occurred_on__lte=timezone.localdate(),
    )
    cases = (
        Brief.objects.filter(
            workspace=w,
            customer=customer,
            priced=True,
            kind="quote",
            state="done",
            reuse_preference=True,
            inputs__strategy__in=policies,
            quote__mode=fields["mode"],
            quote__origin=fields.get("origin", ""),
            quote__destination=fields.get("destination", ""),
            quote__direction=fields.get("direction", ""),
            quote__category=fields.get("category", ""),
            quote__equipment=fields["equipment"],
            selected_at__gte=timezone.now() - timedelta(days=WINDOW),
        )
        .annotate(
            grade=Subquery(latest.values("verdict")[:1]),
            arrival=Subquery(actual.order_by("-pk").values("occurred_on")[:1]),
        )
        .select_related("quote__shipment__consol", "enquiry")
        .defer("instruction", "enquiry__original", "enquiry__body")
        .order_by("-selected_at", "-pk")
    )
    if subject:
        cases = cases.exclude(enquiry=subject)
    seen = set()
    rows = []
    for item in cases[:LIMIT]:
        key = (item.enquiry.source_hash if item.enquiry_id else "") or str(item.pk)
        if key in seen:
            continue
        seen.add(key)
        rows.append((item, assess_case(item)))
    if not rows:
        return None
    counts = Counter(status for _, status in rows)
    observed = counts["met"] + counts["late"]
    # Once arrival evidence is sufficient, subjective votes do not dilute failures.
    eligible = {"met"} if observed >= MINIMUM else {"met", "confirmed"}
    samples = observed + (counts["confirmed"] if observed < MINIMUM else 0)
    votes = Counter(p.inputs["strategy"] for p, status in rows if status in eligible)
    strategy, support = votes.most_common(1)[0] if votes else (None, 0)
    selected = strategy if support >= MINIMUM and support * 100 >= THRESHOLD * samples else None
    refs = []
    for p, status in rows:
        if len(refs) >= 4 or status not in eligible or p.inputs.get("strategy") != strategy:
            continue
        if actor.role in LEADS or actor.pk in (p.actor_id, p.selected_by_id):
            refs.append(dict(id=p.pk, number=p.number, basis=status))
    return dict(
        strategy=selected,
        basis="arrival" if observed >= MINIMUM else "feedback" if not observed else "mixed",
        window=WINDOW,
        threshold=THRESHOLD,
        minimum=MINIMUM,
        limit=LIMIT,
        support=support,
        samples=samples,
        observed=observed,
        late=counts["late"],
        confirmed=counts["confirmed"],
        excluded=counts["excluded"],
        references=refs,
    )

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Separate the plan, the operator's decision, and evidence on the exact output."""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db.models import Prefetch
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from .. import pricing
from ..access import LEADS, Conflict, record_event, require, revise
from ..assistant import workspace_job
from ..billing.models import AccountEntry
from ..followups import followups
from ..ledger import received
from ..metrics.charges import check_tax
from ..milestones import actual_days
from ..models import DecisionReview, Role, Shipment, Stage
from ..money import formatted
from ..movement import stage_words
from ..sales.tracking import status
from .engine import digest, native


def choice_of(plan):
    return next((x for x in plan.brief.get("actions", []) if x["key"] == plan.action), None)


def decision(plan):
    if plan.state != "done":
        return plan.state
    choice = choice_of(plan)
    if not choice:
        return "unknown"
    if plan.run_id and plan.run.snapshot["remaining"]:
        return "override"
    return "adopted" if choice["recommended"] else "override"


def finances(job):
    totals = defaultdict(
        lambda: {
            k: Decimal(0)
            for k in (
                "margin",
                "estimated_ar",
                "estimated_ap",
                "open_ar",
                "open_ap",
                "billed_ar",
                "billed_ap",
                "tax_ar",
                "tax_ap",
                "overdue_ar",
                "overdue_ap",
            )
        }
    )
    items = []
    fees = (
        job.charges.exclude(state="void")
        .order_by("pk")
        .prefetch_related(
            "payments",
            Prefetch(
                "postings", AccountEntry.objects.only("charge", "tax_delta"), to_attr="events"
            ),
        )
    )
    for c in fees:
        code = c.currency
        side = c.direction.lower()
        group = totals[code]
        tax = check_tax(c, sum((e.tax_delta for e in c.events), Decimal(0)))
        if not c.pass_through:
            group["margin"] += (c.amount - tax) * (1 if side == "ar" else -1)
        billed = c.state != "estimated"
        balance = c.amount - received(c) if billed else None
        if billed:
            group["billed_" + side] += c.amount
            group["open_" + side] += balance
            group["tax_" + side] += tax
            if c.due_on and c.due_on < timezone.localdate():
                group["overdue_" + side] += balance
        else:
            group["estimated_" + side] += c.amount
        items.append(
            dict(
                id=c.pk,
                number=c.number,
                version=c.version,
                direction=c.direction,
                currency=code,
                state=c.state,
                amount=formatted(c.amount, code),
                balance=formatted(balance, code) if billed else None,
                due=c.due_on,
                pass_through=c.pass_through,
            )
        )
    return {
        "rows": items,
        "currencies": {
            k: {n: formatted(v, k) for n, v in values.items()}
            for k, values in sorted(totals.items())
        },
        "settled": all(v["balance"] is not None and Decimal(v["balance"]) == 0 for v in items)
        if items
        else None,
    }


def quote_facts(plan, q):
    offer = next((o for o in plan.brief.get("offers", []) if o["key"] == plan.action), None)
    release = getattr(q, "publication", None)
    following = getattr(q, "successor", None)
    current = pricing.totals(q)
    original = None
    differences = []
    if offer:
        original = {
            k: offer.get(k) for k in ("carrier", "currency", "buy", "sell", "margin", "arrival")
        }
        if q.carrier != original["carrier"]:
            differences.append("carrier")
        if set(current) != {original["currency"]}:
            differences.append("currency")
        else:
            for field in ("buy", "sell"):
                if Decimal(current[original["currency"]][field]) != Decimal(original[field]):
                    differences.append(field)
        if q.timing.get("estimated") != original["arrival"]:
            differences.append("arrival")
    return dict(
        id=q.pk,
        number=q.number,
        version=q.version,
        state=q.state,
        carrier=q.carrier,
        issued=release.issued_on if release else None,
        response=release.status if release else "",
        answered=release.replied_on if release else None,
        accepted=q.accepted_at,
        original=original,
        current=current,
        differences=differences,
        successor={"id": following.pk, "number": following.number} if following else None,
        requested=q.timing.get("requested"),
        estimated=q.timing.get("estimated"),
    )


def job_facts(job, offer):
    delivery = status(job)
    if delivery is None:
        dates = actual_days(job)
        delivery = dict(
            id=job.pk,
            number=job.number,
            stage=job.stage,
            arrived=dates.get(Stage.ARRIVED),
            delivered=dates.get(Stage.DELIVERED),
            result="cancelled" if job.stage == Stage.CANCELLED else "",
        )
    delivery["stage_label"] = stage_words(job)
    arrival = delivery["arrived"]
    forecast = (offer or {}).get("arrival")
    delivery["forecast_delta"] = (
        (arrival - date.fromisoformat(forecast)).days
        if arrival and forecast and job.stage != Stage.CANCELLED
        else None
    )
    return delivery


def current(req, plan):
    evidence = dict(
        plan=plan.number,
        decision=decision(plan),
        feedback=plan.outcome,
        engine=plan.brief.get("engine"),
        selected=plan.action,
        intended=plan.brief.get("deadline"),
        changed=sorted(plan.brief.get("changes", {})),
    )
    job = None
    original = None
    if plan.quote_id and plan.priced and req.commercial:
        q = plan.quote
        evidence["quote"] = quote_facts(plan, q)
        original = evidence["quote"]["original"]
        # Never attribute a successor's shipment to an earlier suggestion.
        job = (
            Shipment.objects.filter(workspace=req.workspace, quote=q)
            .select_related("quote", "consol")
            .prefetch_related("legs", "milestones")
            .first()
        )
    if plan.shipment_id:
        job = workspace_job(req.workspace, pk=plan.shipment_id)
    if plan.task_id:
        task = plan.task
        choice = choice_of(plan) or {}
        issue = choice.get("code", "")
        still_active = None
        if job and issue and job.stage != Stage.CANCELLED and plan.state == "done":
            if plan.inputs.get("profit_currency"):
                from .margin import outcome_check

                evidence["margin"] = outcome_check(req, plan, job)
                still_active = evidence["margin"]["active"]
            else:
                still_active = any(x["code"] == issue for x in followups(job))
        withdrawn = plan.state == "withdrawn"
        due = task.due_on
        completed = task.completed_at if not withdrawn else None
        evidence["task"] = dict(
            id=task.pk,
            number=task.number,
            version=task.version,
            issue=issue,
            active=still_active,
            completed=completed,
            due=due,
            original_due=choice.get("due_on"),
            withdrawn=withdrawn,
            on_time=(timezone.localdate(completed) <= due if completed and due else None),
            overdue=bool(not withdrawn and not completed and due and due < timezone.localdate()),
        )
    if plan.enquiry_id:
        mail = plan.enquiry
        evidence["source"] = dict(
            id=mail.pk,
            number=mail.number,
            version=mail.version,
            edition=mail.edition,
            state=mail.state,
            reviewed=mail.reviewed_at,
        )
    if plan.run_id:
        from .prebill.outcome import evidence as billing_result

        evidence["run"] = billing_result(req, plan)
    if plan.bill_id:
        from .billplans import outcome

        evidence["bill"] = outcome(req, plan)
    if job:
        evidence["job"] = job_facts(job, original)
        if plan.priced and req.commercial and job.stage != Stage.CANCELLED:
            evidence["money"] = finances(job)
    return native(evidence)


def report(req, plan):
    view = current(req, plan)
    stamp = digest(view)
    permitted = req.member.role in LEADS
    reviews = []
    if permitted or req.member.role == Role.AUDITOR:
        for row in plan.assessments.select_related("reviewer__user").filter(
            workspace=req.workspace
        ):
            reviews.append(
                dict(
                    id=row.pk,
                    reviewer=row.reviewer.user.get_username(),
                    at=row.created_at,
                    verdict=row.verdict,
                    reason=row.reason,
                    comment=row.comment,
                    evidence=row.evidence,
                    changed=stamp != row.digest,
                )
            )
    return dict(
        evidence=view,
        digest=stamp,
        reviews=reviews,
        can_review=permitted and plan.state == "done",
        version=plan.version,
    )


class Assessment(serializers.Serializer):
    digest = serializers.CharField(min_length=64, max_length=64)
    verdict = serializers.ChoiceField(choices=("aligned", "partial", "missed", "unknown"))
    reason = serializers.ChoiceField(
        choices=(
            "price",
            "timing",
            "scope",
            "capacity",
            "service",
            "documents",
            "payment",
            "cost",
            "input",
            "other",
        )
    )
    comment = serializers.CharField(min_length=3, max_length=600)
    correction = serializers.BooleanField(default=False)


def assess(req, plan):
    require(req, LEADS)
    if plan.state != "done":
        raise ValidationError("仅可复盘已执行且未撤回的方案。")
    form = Assessment(data=req.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    observed = current(req, plan)
    stamp = digest(observed)
    if data["digest"] != stamp:
        raise Conflict("业务结果已变化，请重新查看成效依据。")
    last = plan.assessments.first()
    correcting = data.pop("correction")
    if (
        last
        and last.digest == stamp
        and (
            not correcting
            or all(data[k] == getattr(last, k) for k in ("reason", "verdict", "comment"))
        )
    ):
        raise Conflict("本次业务依据已有评价，更正时请明确确认并记录新判断。")
    if correcting and (not last or last.digest != stamp):
        raise Conflict("仅可更正同一业务依据下最近一次评价。")
    row = DecisionReview.objects.create(
        plan=plan, reviewer=req.member, workspace=req.workspace, evidence=observed, **data
    )
    revise(plan)
    record_event(
        req,
        plan,
        "assess",
        assessment=row.pk,
        verdict=row.verdict,
        reason=row.reason,
        digest=stamp,
        previous=last.pk if last else None,
        correction=correcting,
    )
    return report(req, plan)

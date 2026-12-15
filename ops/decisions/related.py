# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read only direct decision links. The job's own accepted quote is a separate origin."""

from django.db.models import OuterRef, Subquery
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import NotFound

from .. import product
from ..access import COMMERCIAL, FINANCE, LEADS, Conflict, positive_id, require
from ..application.advice import visible
from ..billing.models import FreightBill, FundsOrder
from ..models import DecisionReview, Enquiry, Quote, Role, Shipment, Task
from .results import choice_of

TARGETS = {
    "inbox": (Enquiry, "enquiry_id"),
    "quotes": (Quote, "quote_id"),
    "shipments": (Shipment, "shipment_id"),
    "tasks": (Task, "task_id"),
    "bills": (FreightBill, "bill_id"),
    "funds": (FundsOrder, "payout_id"),
}
BATCH = 8


def summary(p, relation):
    action = choice_of(p) if p.state in ("done", "withdrawn") else None
    return dict(
        id=p.pk,
        number=p.number,
        relation=relation,
        title=p.title,
        state=p.state,
        author=p.actor.user.get_username(),
        created=p.created_at,
        selected_by=p.selected_by.user.get_username() if p.selected_by_id else "",
        selected=p.selected_at,
        recommended=bool(action["recommended"]) if action else None,
        corrections=len(p.brief.get("changes") or {}),
        edition=p.brief.get("bill", {}).get("edition") if p.bill_id else None,
        feedback=p.outcome,
        **({"verdict": p.verdict} if hasattr(p, "verdict") else {}),
    )


def linked(req):
    params = req.query_params
    kind = params.get("kind")
    if kind not in TARGETS:
        raise NotFound()
    if kind in {"bills", "quotes"}:
        require(req, COMMERCIAL)
    if kind == "funds":
        require(req, (*FINANCE, Role.AUDITOR))
    model, field = TARGETS[kind]
    available = model.objects.filter(workspace=req.workspace)
    if model is Task:
        available = product.tasks(req.workspace, available)
    columns = ["pk", "version"]
    if model is Shipment:
        columns.append("quote_id")
    record = get_object_or_404(available.only(*columns), pk=positive_id(params.get("target")))
    if "version" in params and positive_id(params["version"]) != record.version:
        raise Conflict()
    plans = (
        visible(req)
        .order_by("-pk")
        .select_related("actor__user", "selected_by__user")
        .defer("instruction", "inputs", "rationale", "feedback", "signature")
    )
    if req.member.role in (*LEADS, Role.AUDITOR):
        review = DecisionReview.objects.filter(
            workspace=req.workspace, plan_id=OuterRef("pk")
        ).order_by("-pk")
        plans = plans.annotate(verdict=Subquery(review.values("verdict")[:1]))
    direct = plans.filter(**{field: record.pk})
    if "before" in params:
        direct = direct.filter(pk__lt=positive_id(params["before"]))
    entries = list(direct[: BATCH + 1])
    origin = None
    if model is Shipment and req.commercial and record.quote_id:
        proposal = plans.filter(quote_id=record.quote_id, quote__workspace=req.workspace).first()
        if proposal:
            origin = summary(proposal, "accepted")
    relation = "created" if kind in {"quotes", "tasks", "funds"} else "source"
    return dict(
        origin=origin,
        entries=[summary(p, relation) for p in entries[:BATCH]],
        before=entries[BATCH - 1].pk if len(entries) > BATCH else None,
    )

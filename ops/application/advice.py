# SPDX-FileCopyrightText: 2026 yangbobo2021
from urllib.parse import urlencode

from django.db.models import Q

from ..access import DESK, FINANCE, LEADS, STAFF
from ..models import Brief, PlanAssignment, Role


def visible(request):
    rows = Brief.objects.filter(workspace=request.workspace)
    if request.member.role not in (*LEADS, Role.AUDITOR):
        if request.member.role not in STAFF:
            return rows.none()
        referrals = PlanAssignment.objects.filter(
            workspace=request.workspace,
            recipient=request.member,
            state="open",
            role=request.member.role,
        )
        rows = rows.filter(
            Q(actor=request.member)
            | Q(selected_by=request.member)
            | Q(pk__in=referrals.values("plan_id"))
        )
        if request.member.role not in DESK:
            rows = rows.exclude(kind="quote")
    if request.member.role not in (*FINANCE, Role.AUDITOR):
        rows = rows.exclude(kind__in=("bill", "prebill"))
    if not request.commercial:
        rows = rows.filter(priced=False)
    return rows


def valid_recipient(x):
    return x.recipient.active and x.recipient.user.is_active and x.recipient.role == x.role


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


def collection_path(b):
    return "/collections?" + urlencode(dict(party=b.party, code=b.currency))

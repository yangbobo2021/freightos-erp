# SPDX-FileCopyrightText: 2026 yangbobo2021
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

# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db.models import Q

from ..access import LEADS
from ..models import Brief, Role


def visible(request):
    rows = Brief.objects.filter(workspace=request.workspace)
    if request.member.role not in (*LEADS, Role.AUDITOR):
        rows = rows.filter(Q(actor=request.member) | Q(selected_by=request.member))
    if not request.commercial:
        rows = rows.filter(priced=False)
    return rows

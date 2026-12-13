# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Small, role-scoped hints while an office is preparing its first shipment."""

from django.utils import timezone

from .access import DESK, FINANCE, SALES
from .models import Customer, Enquiry, Membership, Quote, Rate


def facts(request):
    ws = request.workspace
    role = request.member.role
    result = {"single": {}}
    if role in FINANCE:
        result["reviewer"] = (
            Membership.objects.filter(
                workspace=ws, active=True, role__in=FINANCE, user__is_active=True
            )
            .exclude(user=request.user)
            .exists()
        )
    if role not in DESK:
        return result

    def present(name, query):
        # Never infer a relationship or a preferred party from an arbitrary last record.
        rows = list(query.order_by("pk").values("id", "number")[:2])
        result[name] = bool(rows)
        if len(rows) == 1:
            result["single"][name] = rows[0]

    present(
        "customers",
        Customer.objects.filter(
            workspace=ws, active=True, duplicate_of=None, relations__icontains='"customer"'
        ),
    )
    present("inbox", Enquiry.objects.filter(workspace=ws).exclude(state__in=("archived", "won")))
    if role in SALES:
        today = timezone.localdate()
        present("quotes", Quote.objects.filter(workspace=ws).exclude(state__in=("void", "won")))
        result["rates"] = Rate.objects.filter(
            workspace=ws, active=True, valid_from__lte=today, valid_until__gte=today
        ).exists()
    return result

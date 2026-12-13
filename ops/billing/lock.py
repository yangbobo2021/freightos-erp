# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Cutoffs include the entire business day. Writers already hold the workspace row."""

from rest_framework.exceptions import ValidationError

from ..localization import message as localized
from .models import PeriodReview


def active(workspace):
    return (
        PeriodReview.objects.filter(workspace=workspace, state="approved", operation="close")
        .exclude(reopenings__state="approved")
        .order_by("-through", "-id")
    )


def check(req, day):
    # A batch may post many charges. Its cut-off cannot change while it holds the office lock.
    if not hasattr(req, "_billing_cutoffs"):
        req._billing_cutoffs = {}
    cache = req._billing_cutoffs
    key = req.workspace.pk
    if key not in cache:
        cache[key] = active(req.workspace).values_list("through", flat=True).first()
    through = cache[key]
    if through and day <= through:
        raise ValidationError(
            localized("账期已锁定至 {0}，请核实业务日。确需补录时请申请重开。", str(through))
        )

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Shared read-only eligibility checks for corrections and their previews."""

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .. import product
from ..charge_sources import ensure_editable
from . import lock, payment_rules


def check(request, payments, group):
    if not payments:
        raise ValidationError("此流水没有有效核销。")
    if group and hasattr(group, "conversion"):
        from .crosspay import whole

        whole(group, payments)
    for p in payments:
        charge = p.charge
        ensure_editable(charge)
        if (
            p.reversed_reason
            or p.workspace_id != request.workspace.pk
            or charge.workspace_id != request.workspace.pk
            or charge.state not in ("invoiced", "paid")
        ):
            raise ValidationError("账单已撤销或核销已冲回。")
        if (
            product.tracked(request.workspace, "customs")
            and charge.pass_through
            and (notice := getattr(charge, "duty_payable", None))
        ):
            if notice.moves.exclude(state__in=("void", "rejected")).exists():
                raise ValidationError("该付款已进入消费税运输，请先核对关联依据。")
        if (
            product.tracked(request.workspace, "liner")
            and charge.agency_movements.filter(voided="").exists()
        ):
            raise ValidationError("该核销已进入船代收支，须先核实原归集凭证。")
    lock.check(request, timezone.localdate())
    return payment_rules.reversible(group) if group else None

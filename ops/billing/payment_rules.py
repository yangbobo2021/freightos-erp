# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reservations, cash references and restoration shared across every settlement entry point."""

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import Conflict, record_event, revise
from ..models import Remittance
from . import lock
from .models import FundsMovement, ReservedPayment

OFFSET = "PF-OFFSET/"


def available(charges, order=None):
    pending = ReservedPayment.objects.filter(charge_id__in=[c.pk for c in charges], active=True)
    if order is not None:
        pending = pending.exclude(order=order)
    if pending.exists():
        raise Conflict("已有待办付款申请。请从资金申请中办理或撤回后重试。")


def check(request, entries, order):
    charges = [c for c, _ in entries]
    available(charges, order)
    if order is None:
        if request.workspace.payment_review and any(c.direction == "AP" for c in charges):
            raise ValidationError("公司已启用付款审批，请从资金申请办理。")
        return
    if order.workspace_id != request.workspace.pk or not (
        order.kind == "payment"
        and order.state == "approved"
        or order.kind == "advance"
        and order.state == "available"
    ):
        raise Conflict("资金申请状态已变更。")


def same_currency(req, currency):
    if (
        "bank_currency" in req.data
        or "bank_amount" in req.data
        or req.data.get("currency", currency) != currency
    ):
        raise ValidationError("请从异币收付核对两端金额和银行凭据。")


def bank_identity(request, direction, party, currency, reference, paid_on, *, internal=False):
    lock.check(request, paid_on)
    if paid_on > timezone.localdate():
        raise ValidationError("收付款日期不能晚于今天。")
    if reference.upper().startswith(OFFSET) != internal:
        raise ValidationError("该流水前缀仅用于内部抵扣。")
    identity = dict(
        workspace=request.workspace, direction=direction, party=party, currency=currency
    )
    if Remittance.objects.filter(**identity, reference__iexact=reference).exists():
        raise Conflict("本单位该方向、币种的流水参考号已登记。")
    return identity


def bank_entry(request, direction, party, currency, reference, amount, paid_on, *, internal=False):
    from ..access import next_number

    identity = bank_identity(
        request, direction, party, currency, reference, paid_on, internal=internal
    )
    return Remittance.objects.create(
        **identity,
        reference=reference,
        actor=request.member,
        number=next_number(request.workspace, "TX"),
        amount=amount,
        paid_on=paid_on,
    )


def reversible(group):
    move = FundsMovement.objects.filter(remittance=group).select_related("order").first()
    if not move:
        return
    if move.kind == "offset":
        if move.order.refunds.filter(state__in=("review", "approved")).exists():
            raise Conflict("请先处理待办的预款退回申请。")
    elif move.kind != "payment":
        raise ValidationError("此收付需在原预款申请中办理退回。")
    return move


def reversed_group(request, group, payments, reason):
    move = reversible(group)
    if not move:
        return
    order = move.order
    changed = sum(p.amount for p in payments)
    if move.kind == "offset":
        revise(
            order,
            remaining=order.remaining + changed,
            state="available",
            last_on=timezone.localdate(),
        )
    elif move.kind == "payment":
        state = "partial" if group.allocations.filter(reversed_reason="").exists() else "reversed"
        revise(order, state=state, last_on=timezone.localdate())
    record_event(
        request, order, "reverse", amount=changed, reason=reason, reference=group.reference
    )

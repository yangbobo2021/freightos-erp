# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Current ledger correction options, amounts and blockers shared with the work assistant."""

from types import SimpleNamespace

from django.utils import timezone, translation
from rest_framework.exceptions import ValidationError

from ..access import Conflict
from ..actions.guidance import Path
from ..foundation.fingerprints import digest
from ..localization import error_fields
from ..models import Charge, Remittance
from ..money import formatted
from ..report_read import consistent_read
from . import reversals

REMITTANCES = "收付流水|Remittances"
CHARGES = "费用结算|Charges"
HISTORY = "核销流水|Settlements"
ENTRY = "收付款详情|Payment details"


def amount(value, currency):
    return f"{currency} {formatted(value, currency)}"


def inspect_allocations(workspace, group, payments, en):
    """Use fresh period checks on both sides of a remote call. Never simulate a write."""
    with translation.override("en" if en else "zh-hans"):
        try:
            move = reversals.check(SimpleNamespace(workspace=workspace), payments, group)
        except (ValidationError, Conflict) as exc:
            message = error_fields(exc.detail)
            return dict(issue=str(message[0] if isinstance(message, list) else message))
    lines = []
    for allocation in payments:
        charge = allocation.charge
        applied = sum(p.amount for p in charge.payments.all() if not p.reversed_reason)
        balance = charge.amount - applied
        lines.append(
            dict(
                label=charge.number + (" · Outstanding" if en else " · 未结余额"),
                to=f"/charges/{charge.id}",
                before=amount(balance, charge.currency),
                after=amount(balance + allocation.amount, charge.currency),
            )
        )
    total = sum(p.amount for p in payments)
    currency = payments[0].charge.currency
    if move and move.kind == "offset":
        order = move.order
        lines.append(
            dict(
                label=order.number + (" · Advance balance" if en else " · 可用预款"),
                to=f"/funds/{order.pk}",
                before=amount(order.remaining, currency),
                after=amount(order.remaining + total, currency),
            )
        )
    explanation = (
        f"{len(payments)} active allocation(s) would be reversed. Open balance increases by {amount(total, currency)}."
        if en
        else f"本次将冲回 {len(payments)} 项有效核销，未结余额合计增加 {amount(total, currency)}。"
    )
    if group and hasattr(group, "conversion"):
        explanation += (
            f" Original bank entry {amount(group.amount, group.currency)}. A full reversal is required."
            if en
            else f"原银行流水为 {amount(group.amount, group.currency)}。异币收付须整笔冲回。"
        )
    return dict(impact=lines, summary=explanation)


def snapshot(obj, path, outcome):
    return dict(
        record=obj.number,
        version=obj.version,
        to=f"/{path.subject}/{obj.pk}",
        basis=digest([obj.version, str(timezone.localdate()), outcome]),
        **outcome,
    )


@consistent_read
def receipt(path, request, selected, now, en, prepare):
    group = (
        Remittance.objects.filter(workspace=request.workspace, pk=selected)
        .select_related("conversion")
        .first()
    )
    if group is None:
        return {}
    items = list(
        group.allocations.filter(reversed_reason="")
        .select_related("charge__shipment")
        .prefetch_related("charge__payments")
        .order_by("charge__number", "id")
    )
    outcome = inspect_allocations(request.workspace, group, items, en)
    return snapshot(group, path, outcome)


@consistent_read
def charge(path, request, selected, now, en, prepare):
    target = (
        Charge.objects.filter(workspace=request.workspace, pk=selected)
        .select_related("shipment")
        .first()
    )
    if target is None:
        return {}
    payments = list(
        target.payments.filter(reversed_reason="")
        .select_related("remittance__conversion", "bank_share")
        .order_by("id")
    )
    if len(payments) > 1:
        outcome = dict(
            issue=(
                "More than one active allocation. Check the intended reference under Settlements."
                if en
                else "这项费用有多笔有效核销，请在核销流水中核对要更正的参考号。"
            )
        )
    elif payments and hasattr(payments[0], "bank_share"):
        outcome = dict(
            issue=(
                "Cross-currency payment. Follow the reference to review the entire transfer."
                if en
                else "异币收付不能单项冲回。请点核销流水的参考号，核对整笔流水。"
            )
        )
    else:
        group = payments[0].remittance if payments else None
        outcome = inspect_allocations(request.workspace, group, payments, en)
    return snapshot(target, path, outcome)


PATHS = (
    Path(
        "cash.reverse",
        "核对收付款核销影响与整笔冲销|Check payment impact and whole reversal",
        "/remittances",
        (
            REMITTANCES,
            ENTRY,
            "核销分摊|Allocations",
            "冲销整笔流水|Reverse payment",
            "冲销原因和凭据|Reason and evidence",
        ),
        "选择收付款预览关联费用和余额。主管办理，须有有效核销，账期开放，关联业务可更正。|Select a remittance for the balance impact. A lead needs active allocations, an open period and eligible underlying records.",
        "整笔冲回所有仍有效的核销。只错一项时从对应费用的核销流水检查单项冲销，异币例外。保留原始凭据，不划转银行资金。|Reverse every remaining allocation. For one error, check the individual charge unless cross-currency. Original evidence stays intact. No bank funds move.",
        "remittances.reverse",
        "remittances",
        follows=("cash.unapply",),
        inspect=receipt,
        reference="TX",
    ),
    Path(
        "cash.unapply",
        "解除一项核销并预览费用余额|Reverse one allocation and check charge balance",
        "/charges",
        (
            CHARGES,
            "费用详情|Charge details",
            HISTORY,
            "核对流水参考号|Check the reference",
            "冲销|Reverse",
        ),
        "选择具体费用，主管核对仍有效的同币种核销、账期和相关业务。异币须按原分摊整笔冲回。|Select the charge and check the active same-currency allocation, accounting period and source records as a lead. Cross-currency reversal must be in full.",
        "只恢复该项核销占用的未结金额，其他核销保留。不作废账单，不向银行退款。|Reopen only that allocation. Keep other allocations and the bill. No bank refund.",
        "charges.reverse",
        "charges",
        follows=("cash.reverse",),
        inspect=charge,
    ),
    Path(
        "bills.approval",
        "独立复核业务账单|Independent bill review",
        "/bills",
        (
            "业务账单|Bills",
            "待复核账单|Bill in review",
            "核对账单行与凭据|Check lines and evidence",
            "复核并入账|Approve & post",
        ),
        "账单已送审，另一名有权财务或主管核对原始费用、调整依据、金额及版本。|Submitted bill and an independent authorised reviewer checking source charges, adjustment evidence, amounts and versions.",
        "复核通过后整单登记应收或应付，核销需要另行办理。|Posts the receivable or payable. Settlement is a separate step.",
        "bills.approve",
    ),
)
SUGGESTIONS = {
    "payments.apply": ("cash.unapply", "cash.reverse"),
    "remittances.cash": ("cash.reverse", "cash.unapply"),
    "bills.review": ("bills.approval",),
}

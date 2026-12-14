# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Keep operational charge records governed by the workflow which issued them."""

from django.db.models import Prefetch
from rest_framework.exceptions import ValidationError

from .access import record_event, revise
from .billing import account as balance
from .billing.identity import reservation
from .billing.models import BillLine
from .models import Charge
from .money import require_amount
from .product import tracked
from .records import ensure_open

ADDITIONAL = {
    "rail": ("rail_posting__bill",),
    "road": ("energy_statement", "road_posting__bill"),
    "stock": ("storage_bill",),
    "customs": ("duty_recovery", "duty_payable"),
}


def with_sources(q, ws):
    related = [
        field for group, fields in ADDITIONAL.items() if tracked(ws, group) for field in fields
    ]
    return (
        q.select_related(
            "workspace",
            "shipment",
            "dwell_share__assessment",
            "hub_posting__clearing",
            "opening_balance__batch",
            *related,
        )
        .defer(
            "opening_balance__batch__data",
            "opening_balance__batch__rows",
            "opening_balance__batch__summary",
            "opening_balance__batch__controls",
        )
        .prefetch_related(
            "hub_sources",
            Prefetch(
                "bill_lines",
                BillLine.objects.filter(reserved=True).select_related("bill"),
                to_attr="current_bill",
            ),
        )
    )


def origin(charge):
    ws = charge.workspace
    if charge.service_customer_id and (opening := getattr(charge, "opening_balance", None)):
        b = opening.batch
        return dict(
            link=f"/opening-balances/{b.pk}",
            number=b.number,
            held=opening.held,
            state="opening" if opening.active else "returned",
            row=opening.row,
            issued_on=opening.issued_on,
            cutoff=b.cutoff,
        )
    if line := reservation(charge):
        b = line.bill
        return dict(link=f"/bills/{b.pk}", number=b.number, held=b.state != "issued", state=b.state)
    if tracked(ws, "rail") and (posted := getattr(charge, "rail_posting", None)):
        b = posted.bill
        return dict(
            link=f"/work/rail-settlements/{b.pk}", number=b.number, held=b.state != "issued"
        )
    if tracked(ws, "road") and (energy := getattr(charge, "energy_statement", None)):
        return dict(
            link=f"/work/fleet-energy/{energy.pk}",
            number=energy.number,
            held=energy.state != "issued",
        )
    if tracked(ws, "road") and (posted := getattr(charge, "road_posting", None)):
        settlement = posted.bill
        return dict(
            link=f"/work/road-settlements/{settlement.pk}",
            number=settlement.number,
            held=settlement.recheck or settlement.state != "issued",
        )
    if tracked(ws, "stock") and (bill := getattr(charge, "storage_bill", None)):
        from .warehouse.rent_service import blocked

        return dict(link=f"/work/storage-bills/{bill.pk}", number=bill.number, held=blocked(bill))
    if charge.pass_through and tracked(ws, "customs"):
        notice = getattr(charge, "duty_recovery", None) or getattr(charge, "duty_payable", None)
        if notice:
            return dict(
                link=f"/work/duty-notices/{notice.pk}",
                number=notice.number,
                held=notice.disputed or notice.state != "issued",
            )
    if share := getattr(charge, "dwell_share", None):
        a = share.assessment
        return dict(
            link=f"/work/container-fees/{a.pk}", number=a.number, held=a.state == "disputed"
        )
    if row := getattr(charge, "hub_posting", None):
        c = row.clearing
        return dict(link=f"/work/hub-clearing/{c.pk}", number=c.number, held=False)
    for c in charge.hub_sources.all():
        if c.state in ("review", "issued"):
            return dict(link=f"/work/hub-clearing/{c.pk}", number=c.number, held=False)
    return None


def ensure_editable(charge):
    if charge.shipment_id:
        ensure_open(charge.shipment)
    elif not charge.service_customer_id:
        raise ValidationError("请核对往来对象。")


def manual(charge):
    if charge.service_customer_id or origin(charge):
        raise ValidationError("此项已关联业务核对单，请从原单处理异议和更正。")


def payable(charge):
    if (origin(charge) or {}).get("held"):
        raise ValidationError("费用存在未解决的异议，暂停核销。")


def issue(
    board,
    source,
    job,
    side,
    party,
    item,
    currency,
    amount,
    invoice,
    due,
    *,
    pass_through=False,
    account=None,
    issue_on=None,
):
    if bool(job) == bool(account):
        raise ValidationError("请指定唯一核算对象。")
    if job:
        ensure_open(job)
    if (job or account).workspace_id != board.ws.pk or source.workspace_id != board.ws.pk:
        raise ValidationError("费用不属于当前公司。")
    c = board.add(
        Charge,
        side,
        shipment=job,
        service_customer=account,
        direction=side,
        party=party,
        item=item,
        currency=currency,
        amount=require_amount(amount, currency),
        invoice=invoice,
        due_on=due,
        state="invoiced",
        pass_through=pass_through,
    )
    balance.invoice(board.req, c, issue_on)
    record_event(
        board.req, c, "invoice", source=source.number, invoice=invoice, due=due, amount=amount
    )
    record_event(board.req, job or account, "charge", charge=c.number, source=source.number)
    return c


def withdraw(board, source, c, evidence):
    from .ledger import received

    ensure_editable(c)
    if c.state == "void" or received(c):
        raise ValidationError("账单已作废或仍有核销流水，请先检查冲销凭证。")
    if c.funds_lines.filter(active=True).exists():
        raise ValidationError("此项有待处理的付款申请，请先撤回。")
    balance.write(board.req, c, "void", -c.amount)
    revise(c, state="void", void_reason=evidence)
    record_event(board.req, c, "void", reason=evidence, source=source.number)

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Keep operational charge records governed by the workflow which issued them."""

from rest_framework.exceptions import ValidationError

from .access import record_event, revise
from .models import Charge
from .money import require_amount
from .records import ensure_open

JOINS = ("dwell_share__assessment", "hub_posting__clearing", "duty_recovery", "duty_payable")


def origin(charge):
    if charge.pass_through:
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


def manual(charge):
    if origin(charge):
        raise ValidationError("此项已关联业务核对单，请从原单处理异议和更正。")


def payable(charge):
    if (origin(charge) or {}).get("held"):
        raise ValidationError("费用存在未解决的异议，暂停核销。")


def issue(
    board, source, job, side, party, item, currency, amount, invoice, due, *, pass_through=False
):
    ensure_open(job)
    if job.workspace_id != board.ws.pk or source.workspace_id != board.ws.pk:
        raise ValidationError("费用不属于当前公司。")
    c = board.add(
        Charge,
        side,
        shipment=job,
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
    record_event(
        board.req, c, "invoice", source=source.number, invoice=invoice, due=due, amount=amount
    )
    record_event(board.req, job, "charge", charge=c.number, source=source.number)
    return c


def withdraw(board, source, c, evidence):
    from .ledger import received

    ensure_open(c.shipment)
    if c.state == "void" or received(c):
        raise ValidationError("账单已作废或仍有核销流水，请先检查冲销凭证。")
    revise(c, state="void", void_reason=evidence)
    record_event(board.req, c, "void", reason=evidence, source=source.number)

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Current balances attributable to one acknowledged service, never a multi-job bill total."""

from collections import defaultdict
from decimal import Decimal
from urllib.parse import urlencode

from django.utils import timezone

from ..billing.identity import reservation
from ..boards.freight import ensure
from ..charge_sources import with_sources
from ..ledger import received
from ..metrics.charges import charge_taxes
from ..models import Charge
from ..money import formatted

ZERO = Decimal(0)
KEYS = (
    "confirmed",
    "unbilled",
    "billed",
    "tax",
    "variance",
    "settled",
    "open",
    "late",
    "held",
    "void",
)


def report_path(case, dates, code, side):
    # Reissued lines may have later registration dates than the original work.
    return "/analytics?" + urlencode(
        dict(
            report="costs",
            group="service_case",
            by="created",
            from_on=min(dates),
            through=max(dates),
            currency=code,
            metric="unpaid_" + side,
            f_service_case=case.pk,
        )
    )


def breakdown(case, plan):
    if plan.included:
        return dict(status="included", groups=[], lines=[])
    ws = case.workspace
    fees = Charge.objects.filter(
        workspace=ws,
        shipment_id=case.shipment_id,
        service_posting__workspace=ws,
        service_posting__plan=plan,
    )
    taxes = {c.pk: tax for c, tax in charge_taxes(fees)}
    charges = {}
    superseded = {}
    for c in with_sources(fees, ws).select_related("service_posting").prefetch_related("payments"):
        posting = c.service_posting
        ensure(c.direction == posting.side and c.pk in taxes, "请核对追加服务的费用关联。")
        key = (posting.position, posting.side)
        if posting.replaces_id:
            ensure(posting.replaces_id not in superseded, "请核对追加服务的费用关联。")
            superseded[posting.replaces_id] = (key, c)
        else:
            charges[key] = c
    groups = defaultdict(lambda: dict.fromkeys(KEYS, ZERO))
    dates = defaultdict(list)
    lines = []
    today = timezone.localdate()
    for position, item in enumerate(plan.costs, 1):
        code = item["currency"]
        for side, field in (("AR", "sell"), ("AP", "buy")):
            confirmed = Decimal(item[field])
            if not confirmed:
                continue
            c = charges.pop((position, side), None)
            ensure(c and c.currency == code, "请核对追加服务的费用关联。")
            prior = []
            while c.pk in superseded:
                key, current = superseded.pop(c.pk)
                ensure(
                    key == (position, side) and current.currency == code and c.state == "void",
                    "请核对追加服务的费用关联。",
                )
                prior.append(dict(number=c.number, to=f"/charges/{c.pk}"))
                c = current
            bill_line = reservation(c)
            bill = bill_line.bill if bill_line else None
            if bill:
                ensure(bill.workspace_id == ws.pk, "请核对追加服务的费用关联。")
            current = dict.fromkeys(KEYS, ZERO)
            current["confirmed"] = confirmed
            if c.state == "void":
                current["void"] = confirmed
            elif c.state == "estimated":
                current["unbilled"] = c.amount
            else:
                settled = received(c)
                balance = c.amount - settled
                ensure(
                    c.state in ("invoiced", "paid") and ZERO <= balance <= c.amount and c.due_on,
                    "请核对追加服务的费用关联。",
                )
                current.update(
                    billed=c.amount,
                    tax=taxes[c.pk],
                    variance=c.amount - confirmed,
                    settled=settled,
                    open=balance,
                )
                if c.due_on < today:
                    current["late"] = balance
                if bill and bill.state != "issued":
                    current["held"] = balance
            if c.state != "void":
                dates[code].append(timezone.localdate(c.created_at))
            group = groups[code, side]
            for k, value in current.items():
                group[k] += value
            lines.append(
                dict(
                    position=position,
                    prior=prior,
                    number=c.number,
                    to=f"/charges/{c.pk}",
                    side=side,
                    currency=code,
                    state=c.state,
                    item=c.item,
                    party=c.party,
                    invoice=c.invoice,
                    version=c.version,
                    due=str(c.due_on or ""),
                    bill=bill.number if bill else "",
                    link=f"/bills/{bill.pk}" if bill else "",
                    bill_state=bill.state if bill else "",
                    **{k: formatted(v, code) for k, v in current.items()},
                )
            )
    ensure(not charges and not superseded, "请核对追加服务的费用关联。")
    totals = []
    for (code, side), values in sorted(groups.items()):
        group = dict(currency=code, side=side, **{k: formatted(v, code) for k, v in values.items()})
        if dates[code] and values["confirmed"] > values["void"]:
            group["report"] = report_path(case, dates[code], code, side)
        totals.append(group)
    return dict(status="fulfilled", groups=totals, lines=lines)

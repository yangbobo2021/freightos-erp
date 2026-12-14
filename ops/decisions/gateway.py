# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Look for unsettled obligations to the same party, without netting or crossing jobs."""

from decimal import Decimal

from ..access import Conflict
from ..hubs.models import HubPosting
from ..ledger import received
from ..money import formatted


def context(bill):
    posting = getattr(bill, "gateway_posting", None)
    if not posting:
        return
    origin = posting.clearing
    if bill.workspace_id != posting.workspace_id or origin.workspace_id != bill.workspace_id:
        raise Conflict()
    same = (
        HubPosting.objects.filter(
            workspace=bill.workspace, clearing=origin, party_id=posting.party_id
        )
        .select_related("charge", "bill")
        .prefetch_related("charge__payments")
        .order_by("pk")
    )
    rows = []
    disputed = False
    arrears = {"AR": Decimal(0), "AP": Decimal(0)}
    for row in same:
        c = row.charge
        b = row.bill
        if (
            c.workspace_id != bill.workspace_id
            or c.currency != bill.currency
            or c.shipment_id != origin.plan.shipment_id
            or b
            and (
                b.workspace_id != bill.workspace_id
                or b.currency != bill.currency
                or b.direction != c.direction
            )
        ):
            raise Conflict()
        if c.state == "void":
            continue
        amount = c.amount - received(c)
        if amount < 0 or (c.state == "paid") != (amount == 0):
            raise Conflict()
        flag = bool(b and b.state in ("held", "adjusting"))
        disputed |= flag
        arrears[c.direction] += amount
        rows.append(
            dict(
                number=b.number if b else c.number,
                to=f"/bills/{b.pk}" if b else f"/charges/{c.pk}",
                change=bool(row.change_id),
                version=c.version,
                edition=b.version if b else None,
                side=c.direction,
                held=flag,
                due=str(c.due_on),
                open=formatted(amount, c.currency),
            )
        )
    pending = origin.changes.filter(state="review").first()
    proposal = None
    if pending:
        for part in pending.report["shares"][1:]:
            if part["id"] == posting.party_id and (delta := Decimal(part["change"])):
                proposal = dict(
                    number=pending.number,
                    side="AP" if delta > 0 else "AR",
                    amount=formatted(abs(delta), bill.currency),
                    version=pending.version,
                )
    obstacle = ""
    if proposal:
        obstacle = "gateway_review"
    elif disputed:
        obstacle = "gateway_dispute"
    elif arrears["AR"] and arrears["AP"]:
        obstacle = "gateway_both"
    return dict(
        number=origin.number,
        to=f"/work/hub-clearing/{origin.pk}",
        adjustment=bool(posting.change_id),
        pending=proposal,
        reason=obstacle,
        lines=rows,
        ar=formatted(arrears["AR"], bill.currency),
        ap=formatted(arrears["AP"], bill.currency),
    )


def explain(q, gateway, code):
    t = q.t
    text = t(
        f"同一分润中该方未结应收 {code} {gateway['ar']}，未结应付 {code} {gateway['ap']}。两侧分别列示，未作抵扣。",
        f"This party in the allocation has {code} {gateway['ar']} open AR and {code} {gateway['ap']} open AP. No offset applied.",
    )
    if p := gateway["pending"]:
        side = t("应收", "AR") if p["side"] == "AR" else t("应付", "AP")
        text += t(
            f" 待复核差额 {p['number']} 为{side} {code} {p['amount']}，未计入。",
            f" Pending change {p['number']} for {side} {code} {p['amount']} is excluded.",
        )
    if gateway["reason"]:
        text += t(" 请先核对分润。", " Review the allocation first.")
    return text

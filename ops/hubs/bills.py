# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One counterparty per bill. The approved allocation owns posting and reversal."""

from datetime import date
from decimal import Decimal

from django.utils import timezone

from ..access import Conflict, next_number, record_event, revise
from ..billing import credits, lock
from ..billing.identity import check_reference
from ..billing.impact import capture
from ..billing.models import BillLine, FreightBill
from ..billing.snapshot import office_of, references
from ..boards.base import external, table
from ..boards.freight import ensure
from ..models import Customer
from ..money import formatted
from ..records import ensure_open


def parties(job, report, *, change=False, income=None):
    if not change and not income:
        yield job.customer_id, report["client"], -Decimal(report["revenue"])
    for row in report["shares"][1:]:
        amount = Decimal(row["change" if change else "balance"])
        if amount:
            yield row["id"], row["name"], amount


def basis(req, job, report, ref, day, due, *, change=False, income=None):
    if not day:
        return {}
    ensure(day <= timezone.localdate(), "账单日期晚于今天，请在开立日再提交。")
    ensure(day <= due, "到期日不能早于账单日期。")
    lock.check(req, day)
    rows = list(parties(job, report, change=change, income=income))
    contacts = Customer.objects.filter(workspace=req.workspace, active=True).in_bulk(
        [pk for pk, _, _ in rows]
    )
    entries = []
    for pk, name, amount in rows:
        contact = contacts.get(pk)
        ensure(contact is not None and name == contact.name, "请核对分润账单抬头与当前往来单位。")
        side = "AP" if amount > 0 else "AR"
        entries.append(
            dict(
                id=pk,
                direction=side,
                party=name,
                address=contact.address,
                identity=check_reference(req.workspace, side, name, ref),
                amount=formatted(abs(amount), report["code"]),
            )
        )
    ensure(entries, "本次没有需要单独出账的往来。")
    ensure(
        len({x["identity"] for x in entries}) == len(entries),
        "同一批次存在相同往来方和方向，请核对货主与代理。",
    )
    # Only the job number and lane may leave the allocation record.
    shipment = dict(references(job), reference="", master="", house="", booking="")
    return dict(office=office_of(req.workspace), on=str(day), shipment=shipment, entries=entries)


def verify(board, r, change):
    src = change or r
    if not src.billing:
        return
    day = date.fromisoformat(src.billing["on"])
    if src.billing != basis(
        board.req,
        r.plan.shipment,
        src.report,
        src.reference,
        day,
        src.due,
        change=bool(change),
        income=r.income_id,
    ):
        raise Conflict("结算抬头或账单依据已变化，请退回重新制单。")
    return day


def bind(board, src, posting, day):
    # issue() already made the sole charge and journal entry. The bill
    # reserves this exact amount and adds the same lifecycle as grouped bills.
    c = posting.charge
    record = next(
        e
        for e in src.billing["entries"]
        if e["id"] == posting.party_id and e["direction"] == c.direction
    )
    if record["party"] != c.party or Decimal(record["amount"]) != c.amount:
        raise Conflict()
    b = board.add(
        FreightBill,
        "BI" if c.direction == "AR" else "VB",
        direction=c.direction,
        party=c.party,
        currency=c.currency,
        state="issued",
        reference=src.reference,
        identity=record["identity"],
        issue_on=day,
        due_on=src.due,
        office=src.billing["office"],
        address=record["address"],
        evidence=src.number,
        preparer=src.author,
        reviewer=board.req.member,
        submitted_at=src.created_at,
        approved_at=timezone.now(),
    )
    line = board.add(
        BillLine,
        bill=b,
        edition=1,
        sequence=1,
        charge=c,
        charge_version=c.version,
        shipment=src.billing["shipment"],
        item=c.item,
        estimate=c.amount,
        amount=c.amount,
    )
    revise(posting, bill=b)
    return b, line


def finalize(req, pairs):
    # Every profit snapshot observes the whole approved batch.
    for bill, line in pairs:
        projection = capture(req, bill, [line])
        record_event(
            req,
            bill,
            "approve",
            edition=1,
            reference=bill.reference,
            source=bill.evidence,
            amount=line.amount,
            currency=bill.currency,
            comparison=projection.digest,
            compared=False,
        )


def header_table(src):
    return table(
        "待核分方账单|Proposed bills",
        [
            "出账主体|Issuer",
            "往来方|Party",
            "地址|Address",
            "批号|Reference",
            "方向|Side",
            "金额|Amount",
            "业务日|Issue date",
            "到期日|Due date",
        ],
        [
            [
                src.billing["office"]["name"],
                x["party"],
                x["address"],
                src.reference,
                x["direction"],
                x["amount"] + " " + src.report["code"],
                src.billing["on"],
                str(src.due),
            ]
            for x in src.billing["entries"]
        ],
    )


def proof_table(r):
    from ..billing.models import BillCredit

    claims = (
        BillCredit.objects.filter(
            workspace_id=r.workspace_id, state="pending", bill__gateway_posting__clearing=r
        )
        .select_related("bill", "prepared__user")
        .order_by("pk")
    )
    return table(
        "待核对冲销|Pending reversals",
        ["账单|Bill", "往来方|Party", "冲销号|Credit", "申请人|Requested by", "申请依据|Evidence"],
        [
            [
                external(x.bill, "bills"),
                x.bill.party,
                x.number,
                x.prepared.user.username,
                x.evidence,
            ]
            for x in claims
        ],
    )


def pending(r):
    return r.postings.filter(bill__state="adjusting").exists()


def batch(r, change):
    from ..billing.views import bill_query

    group = list(r.postings.filter(change=change).order_by("id"))
    bills = bill_query().filter(workspace_id=r.workspace_id).in_bulk([p.bill_id for p in group])
    if not group or len(group) != len(bills):
        raise Conflict()
    for p in group:
        b = bills[p.bill_id]
        if len(b.current_lines) != 1 or b.current_lines[0].charge_id != p.charge_id:
            raise Conflict()
        yield p, b


def request_void(board, r, change, evidence):
    ensure_open(r.plan.shipment)
    req = board.req
    for posting, b in batch(r, change):
        credits.propose(
            req,
            b,
            posting=posting,
            payload=dict(
                kind="reverse",
                reference=next_number(req.workspace, "HV"),
                issued_on=str(timezone.localdate()),
                reason=(change or r).number,
                evidence=evidence,
            ),
        )


def resolve(board, r, change, decision, reason):
    from .common import touch

    ensure_open(r.plan.shipment)
    for posting, b in batch(r, change):
        credits.decide(board.req, b, decision, reason, posting=posting)
    if decision == "approve":
        src = change or r
        revise(src, state="void", void_reason=reason)
        if change:
            record_event(board.req, change, "withdraw", r.number, reason=reason)
        touch(board.req, r.plan.shipment, "hub_withdrawal", source=src.number)

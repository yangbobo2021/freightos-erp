# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal

from ..money import formatted


def office_of(ws):
    return dict(
        name=ws.name, code=ws.code, tax_id=ws.tax_number, address=ws.address, country=ws.country
    )


def references(job):
    return dict(
        id=job.pk,
        number=job.number,
        reference=job.reference,
        mode=job.mode,
        direction=job.direction,
        origin=job.origin,
        destination=job.destination,
        master=job.consol.mbl if job.consol_id else "",
        house=job.hbl,
        booking=job.booking,
    )


def header(b):
    return dict(
        number=b.number,
        direction=b.direction,
        party=b.party,
        currency=b.currency,
        version=b.version,
        state=b.state,
        edition=b.edition,
        reference=b.reference,
        issue_on=str(b.issue_on),
        due_on=str(b.due_on),
        office=b.office,
        address=b.address,
        tax_id=b.tax_id,
        memo=b.memo,
        evidence=b.evidence,
        preparer=b.preparer.user.username,
        preparer_id=b.preparer_id,
        reviewer=b.reviewer.user.username if b.reviewer_id else "",
        submitted_at=b.submitted_at.isoformat() if b.submitted_at else None,
        approved_at=b.approved_at.isoformat() if b.approved_at else None,
        reason=b.reason,
    )


def bank_share(payment):
    if share := getattr(payment, "bank_share", None):
        code = payment.remittance.currency
        return dict(currency=code, amount=formatted(share.bank_amount, code))


def line_data(row, code, *, actual=True, bank=False):
    c = row.charge
    payments = (
        [
            dict(
                id=p.pk,
                amount=formatted(p.amount, code),
                paid_on=str(p.paid_on),
                reference=p.reference,
                remittance=p.remittance_id,
                reversed_reason=p.reversed_reason,
                **({"bank_share": share} if bank and (share := bank_share(p)) else {}),
            )
            for p in c.payments.all()
        ]
        if actual
        else []
    )
    paid = sum((Decimal(p["amount"]) for p in payments if not p["reversed_reason"]), Decimal(0))
    due = c.amount - paid if actual and c.state == "invoiced" else 0
    current = (
        (0 if c.state == "void" else c.amount) if actual and c.state != "estimated" else row.amount
    )
    return dict(
        current=formatted(current, code),
        credit=formatted(row.amount - current, code),
        sequence=row.sequence,
        charge=row.charge_id,
        number=c.number,
        version=c.version if actual else row.charge_version,
        state=c.state if actual else "estimated",
        shipment=row.shipment,
        item=row.item,
        estimate=formatted(row.estimate, code),
        amount=formatted(row.amount, code),
        tax=formatted(row.tax, code),
        net=formatted(row.amount - row.tax, code),
        variance=formatted(row.amount - row.estimate, code),
        paid=formatted(paid, code),
        balance=formatted(due, code),
        reason=row.reason,
        note=row.note,
        payments=payments,
    )


def totals(rows, code):
    return dict(
        items=len(rows),
        jobs=len({line["shipment"]["id"] for line in rows}),
        **{
            k: formatted(sum(Decimal(r[k]) for r in rows), code)
            for k in (
                "amount",
                "tax",
                "net",
                "estimate",
                "variance",
                "paid",
                "balance",
                "credit",
                "current",
            )
        },
    )

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Derive balanced freight vouchers from the effective, original-currency records.

The register owns no editable amounts. Unapplied cash is sourced from the bank
event. Applications are sourced from the allocations and never repeat the cash.
"""

import hashlib
import json
from collections import defaultdict
from decimal import Decimal
from heapq import merge
from operator import itemgetter

from django.db.models import OuterRef, Subquery
from rest_framework.exceptions import ValidationError

from ..money import formatted
from .models import AccountEntry, BillLine, CostAccrual, FundsMovement

ACCOUNTS = {
    "cash": ("收付资金", "Cash movements"),
    "exchange": ("异币收付过渡", "Cross-currency clearing"),
    "receivable": ("客户应收", "Receivables"),
    "prepaid": ("供应商预付", "Supplier advances"),
    "payable": ("供应商应付", "Payables"),
    "deposit": ("客户预收", "Customer deposits"),
    "accrued": ("待收单预提", "Accrued costs"),
    "sale": ("服务收入", "Services billed"),
    "cost": ("服务成本", "Service costs"),
    "sales_tax": ("应收单列税额", "Tax on sales"),
    "cost_tax": ("应付单列税额", "Tax on purchases"),
    "pass": ("代收代付", "Pass-through"),
    "prior": ("期初往来对应额", "Opening balance offset"),
}
ZERO = Decimal(0)


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def scope(model, workspace, after, through, field):
    q = model.objects.filter(workspace=workspace, **{field + "__lte": through})
    if after:
        q = q.filter(**{field + "__gt": after})
    return q.order_by(field, "pk")


def voucher(key, day, event, currency, direction, moves, **details):
    debit = sum(v for v in moves.values() if v > 0)
    credit = -sum(v for v in moves.values() if v < 0)
    if debit != credit or not debit or direction not in ("AR", "AP"):
        raise ValidationError("凭证的借贷发生额不一致，请核实业务来源。")
    return dict(
        id=key,
        day=day.isoformat(),
        event=event,
        currency=currency,
        direction=direction,
        lines=[
            dict(
                account=k,
                debit=formatted(max(v, ZERO), currency),
                credit=formatted(max(-v, ZERO), currency),
            )
            for k, v in moves.items()
            if v
        ],
        **details,
    )


def postings(workspace, after, through):
    bills = BillLine.objects.filter(
        charge_id=OuterRef("charge_id"), reserved=True, bill__approved_at__isnull=False
    ).order_by()
    query = (
        scope(AccountEntry, workspace, after, through, "effective_on")
        .annotate(bill_id=Subquery(bills.values("bill_id")[:1]))
        .values(
            "id",
            "actor_id",
            "charge_id",
            "event",
            "effective_on",
            "key",
            "reference",
            "inferred",
            "bill_id",
            "delta",
            "tax_delta",
            "charge__currency",
            "charge__direction",
            "charge__party",
            "charge__item",
            "charge__number",
            "charge__pass_through",
            "charge__shipment_id",
            "charge__shipment__number",
            "payment__remittance_id",
            "payment__remittance__currency",
            "payment__bank_share__bank_amount",
            "payment__remittance__number",
            "payment__remittance__funds_move__kind",
            "payment__remittance__funds_move__order_id",
        )
    )
    for r in query.iterator(chunk_size=500):
        direction = r["charge__direction"]
        sale = direction == "AR"
        sign = 1 if sale else -1
        value = sign * r["delta"]
        tax = sign * r["tax_delta"]
        event = r["event"]
        moves = {"receivable" if sale else "payable": value}
        if event in ("opening", "opening_return"):
            if tax:
                raise ValidationError("原单或更正的税额与费用不符。")
            moves["prior"] = -value
        elif event in ("invoice", "credit", "void"):
            if not 0 <= abs(tax) <= abs(value) or tax * value < 0:
                raise ValidationError("原单或更正的税额与费用不符。")
            account = "pass" if r["charge__pass_through"] else ("sale" if sale else "cost")
            moves[account] = tax - value
            moves["sales_tax" if sale else "cost_tax"] = -tax
        elif event in ("payment", "reversal"):
            if r["payment__bank_share__bank_amount"] is not None:
                moves["exchange"] = -value
                event = "fx_payment" if event == "payment" else "fx_reversal"
            elif r["payment__remittance__funds_move__kind"] == "offset":
                moves["deposit" if sale else "prepaid"] = -value
                event = "offset" if event == "payment" else "restore"
            else:
                moves["cash"] = -value
        else:
            raise ValidationError("无法识别此账款变动，请核实来源。")
        key = f"J{r['id']:09d}"
        details = dict(
            actor=r["actor_id"],
            party=r["charge__party"],
            number=r["charge__number"],
            item=r["charge__item"],
            charge=r["charge_id"],
            bill=r["bill_id"],
            correction=r["key"] if event == "credit" else "",
            reference=r["reference"],
            shipment=r["charge__shipment_id"],
            job=r["charge__shipment__number"] or "",
            remittance=r["payment__remittance_id"],
            transfer=r["payment__remittance__number"] or "",
            funds=r["payment__remittance__funds_move__order_id"],
            inferred=r["inferred"],
        )
        day = r["effective_on"]
        yield voucher(key, day, event, r["charge__currency"], direction, moves, **details)
        # One partner voucher for each nonzero share, never a second header cash line.
        if event in ("fx_payment", "fx_reversal") and (
            share := r["payment__bank_share__bank_amount"]
        ):
            paid = event == "fx_payment"
            cash = (sign if paid else -sign) * share
            yield voucher(
                key + "-B",
                day,
                "fx_cash" if paid else "fx_return",
                r["payment__remittance__currency"],
                direction,
                {"cash": cash, "exchange": -cash},
                **details,
            )


def deposits(workspace, after, through):
    query = (
        scope(FundsMovement, workspace, after, through, "remittance__paid_on")
        .filter(kind__in=("advance", "refund"))
        .select_related("order__shipment", "remittance")
    )
    for r in query.iterator(chunk_size=300):
        o = r.order
        tx = r.remittance
        # Refund instructions use the opposite direction from the original deposit.
        inbound = tx.direction == "AR"
        customer = inbound == (r.kind == "advance")
        cash = tx.amount if inbound else -tx.amount
        yield voucher(
            f"D{r.pk:09d}",
            tx.paid_on,
            r.kind,
            tx.currency,
            "AR" if customer else "AP",
            {"cash": cash, "deposit" if customer else "prepaid": -cash},
            actor=tx.actor_id,
            party=tx.party,
            number=o.number,
            funds=o.pk,
            reference=tx.reference,
            shipment=o.shipment_id,
            job=o.shipment.number,
            remittance=tx.pk,
            transfer=tx.number,
            inferred=False,
        )


def accruals(workspace, after, through, close):
    field = "closed_on" if close else "service_on"
    query = scope(CostAccrual, workspace, after, through, field).select_related("charge__shipment")
    for r in query.iterator(chunk_size=300):
        c = r.charge
        amount = -r.amount if close else r.amount
        # Later receipt of an invoice must not change any field on the initial accrual.
        yield voucher(
            f"{'R' if close else 'A'}{r.pk:09d}",
            getattr(r, field),
            r.state if close else "accrued",
            c.currency,
            "AP",
            {"cost": amount, "accrued": -amount},
            actor=r.closed_by_id if close else r.actor_id,
            party=c.party,
            number=r.number,
            item=c.item,
            charge=c.pk,
            accrual=r.pk,
            reference=r.invoice if close and r.invoice else c.number,
            shipment=c.shipment_id,
            job=c.shipment.number,
            inferred=False,
        )


def vouchers(workspace, after, through):
    return merge(
        postings(workspace, after, through),
        deposits(workspace, after, through),
        accruals(workspace, after, through, False),
        accruals(workspace, after, through, True),
        key=itemgetter("day", "id"),
    )


class Register:
    """A bounded-memory trial balance, with one cumulative opening per account."""

    def __init__(self, workspace, previous, through, revision):
        self.header = dict(
            schema=1,
            workspace=workspace.pk,
            after=str(previous.through) if previous else None,
            through=str(through),
            previous=previous.pk if previous else None,
            prior_digest=previous.digest if previous else "",
            revision=revision,
        )
        self.hash = hashlib.sha256(encode(self.header))
        self.count = 0
        self.inferred = 0
        self.lines = 0
        self.counts = defaultdict(int)
        self.accounts = defaultdict(lambda: defaultdict(lambda: [ZERO, ZERO, ZERO]))
        if previous:
            for book in previous.summary["books"]:
                for row in book["accounts"]:
                    closing = Decimal(row["closing"])
                    if closing:
                        self.accounts[book["currency"]][row["account"]][0] = closing

    def record(self, v):
        self.hash.update(b"\n" + encode(v))
        self.count += 1
        self.inferred += int(v["inferred"])
        code = v["currency"]
        self.counts[code] += 1
        self.lines += len(v["lines"])
        for row in v["lines"]:
            totals = self.accounts[code][row["account"]]
            totals[1] += Decimal(row["debit"])
            totals[2] += Decimal(row["credit"])

    def book(self, code):
        rows = []
        accounts = self.accounts[code]
        for key in ACCOUNTS:
            if key not in accounts:
                continue
            opening, debit, credit = accounts[key]
            closing = opening + debit - credit
            rows.append(
                dict(
                    account=key,
                    opening=formatted(opening, code),
                    debit=formatted(debit, code),
                    credit=formatted(credit, code),
                    closing=formatted(closing, code),
                )
            )
        start, dr, cr = (sum(items, ZERO) for items in zip(*accounts.values(), strict=True))
        if len(rows) != len(accounts) or start != ZERO or dr != cr:
            raise ValidationError("业务账借贷或上期结余不平，请核实凭证。")
        return dict(
            currency=code,
            count=self.counts[code],
            debit=formatted(dr, code),
            credit=formatted(cr, code),
            accounts=rows,
        )

    def finish(self):
        data = dict(
            **self.header,
            count=self.count,
            inferred=self.inferred,
            lines=self.lines,
            books=[self.book(c) for c in sorted(self.accounts)],
        )
        checksum = self.hash.copy()
        checksum.update(b"\n" + encode(data))
        return data | {"digest": checksum.hexdigest()}

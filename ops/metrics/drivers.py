# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Explain the same native figures as the job report, without guessing charge lineage."""

from decimal import Decimal

from .. import pricing
from ..billing.models import BillLine
from ..money import formatted

ZERO = Decimal(0)
EFFECTS = ("basis", "issue", "revision", "tax")
SIDES = (("AR", "sell", 1), ("AP", "buy", -1))


def bill_sources(ws, job):
    # A reserved line can be a tentative draft. Its proposed price is not a fact.
    confirmed = BillLine.objects.filter(
        bill__workspace=ws,
        charge__workspace=ws,
        charge__shipment_id=job.pk,
        reserved=True,
        bill__approved_at__isnull=False,
        charge__state__in=("invoiced", "paid"),
        charge__pass_through=False,
    ).values(
        "charge_id",
        "bill_id",
        "bill__number",
        "bill__version",
        "edition",
        "sequence",
        "estimate",
        "amount",
        "tax",
    )
    return {line["charge_id"]: line for line in confirmed}


def group():
    return dict(baseline=ZERO, quoted=ZERO, issued=ZERO, current=ZERO, vat=ZERO, offer=[], fees=[])


def explanation(code, offer, lines, bills, profit):
    """Use a signed contribution for a change in either income or expense."""
    if profit is None:
        return None

    def money(value):
        return formatted(value if value else ZERO, code)

    groups = {}
    quoted = profit["quoted_profit"] is not None
    if quoted:
        for i, r in enumerate(pricing.entries(offer), 1):
            if r["currency"] != code:
                continue
            for side, kind, _ in SIDES:
                if r[kind]:
                    bucket = groups.setdefault((side, r["item"]), group())
                    bucket["quoted"] += r[kind]
                    bucket["offer"].append(dict(sequence=i, amount=money(r[kind])))

    for c, tax in lines:
        v = groups.setdefault((c.direction, c.item), group())
        issued = bills.get(c.pk)
        base = issued["estimate"] if issued else c.amount
        original = issued["amount"] if issued else c.amount
        v["baseline"] += base
        v["issued"] += original
        v["current"] += c.amount
        v["vat"] += tax
        v["fees"].append(
            dict(
                id=c.pk,
                number=c.number,
                version=c.version,
                state=c.state,
                party=c.party,
                amount=money(c.amount),
                tax=money(tax),
                net=money(c.amount - tax),
                bill=dict(
                    id=issued["bill_id"],
                    number=issued["bill__number"],
                    version=issued["bill__version"],
                    revision=issued["edition"],
                    sequence=issued["sequence"],
                    estimate=money(base),
                    amount=money(original),
                    tax=money(issued["tax"]),
                )
                if issued
                else None,
            )
        )

    rows = []
    totals = {k: ZERO for k in EFFECTS}
    baseline = ZERO
    for (side, item), v in groups.items():
        factor = 1 if side == "AR" else -1
        impact = dict(
            basis=(v["baseline"] - v["quoted"]) * factor if quoted else ZERO,
            issue=(v["issued"] - v["baseline"]) * factor,
            revision=(v["current"] - v["issued"]) * factor,
            tax=-factor * v["vat"],
        )
        baseline += factor * v["baseline"]
        for k, x in impact.items():
            totals[k] += x
        net = v["current"] - v["vat"]
        effect = sum(impact.values(), ZERO)
        drift = max(EFFECTS, key=lambda k: abs(impact[k]))
        rows.append(
            dict(
                side=side,
                item=item,
                quoted=money(v["quoted"]) if quoted else None,
                baseline=money(v["baseline"]),
                net=money(net),
                amount=money(v["current"]),
                tax=money(v["vat"]),
                impact={k: money(x) if k != "basis" or quoted else None for k, x in impact.items()},
                change=money(effect) if quoted else None,
                contribution=money(factor * net),
                largest=drift if impact[drift] else "",
                offer=v["offer"],
                fees=sorted(v["fees"], key=lambda r: r["id"]),
            )
        )
    # Rank by signed change only when a comparable quote exists. Otherwise rank by net exposure.
    order = "change" if quoted else "contribution"
    rows.sort(key=lambda r: (Decimal(r[order]), r["side"], r["item"]))
    return dict(
        quoted=quoted,
        baseline=money(baseline),
        impact={k: money(x) if k != "basis" or quoted else None for k, x in totals.items()},
        lower=quoted and Decimal(profit["profit_delta"]) < 0,
        loss=Decimal(profit["profit"]) < 0,
        groups=rows,
    )


def ranked(info):
    """Report the largest negative and positive sides separately, even if they cancel."""
    key = "change" if info["quoted"] else "contribution"
    rows = info["groups"]
    if rows and Decimal(rows[0][key]) < 0:
        yield "negative", rows[0]
    if rows and Decimal(rows[-1][key]) > 0:
        yield "positive", rows[-1]

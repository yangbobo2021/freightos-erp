# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Dated filing evidence belongs to the inspected invoice edition that triggered it."""

from datetime import date
from decimal import Decimal

from django.utils import timezone

from ..access import revise
from ..billing.identity import key
from ..boards.forms import Lookup
from ..boards.freight import ensure
from ..contracts.calendar import offset
from .engine import today
from .models import FeeDispute

RELATED = Lookup(
    FeeDispute,
    ("reference", "assessment__number"),
    lambda row: f"{row.assessment.number} · {row.reference} · {row.raised}",
    lambda q, req, a: (
        q.filter(
            assessment__unit_id=a.unit_id,
            assessment__side="AR",
            assessment__regime="nvocc",
            assessment__tariff__kind=a.tariff.kind,
            assessment__tariff__flow=a.tariff.flow,
            calculation__isnull=False,
        )
        .exclude(assessment__state="void")
        .select_related("assessment")
    ),
)


def basis(c):
    if row := c.inspections.first():
        return row, row.document
    return None, c.invoice


def applicable(c, row):
    edition = row.edition if row else None
    return [r for r in c.deadlines if r.get("inspection") == edition]


def current_deadline(c):
    row, values = basis(c)
    dates = applicable(c, row)
    if dates:
        return dates[-1]["through"]
    if row:
        return str(row.file_by) if row.file_by else None
    return values.get("dispute_by")


def can_extend(a, notice=False):
    if a.state not in ("approved", "posted", "disputed") or a.regime == "contract":
        return False
    if notice and a.side != "AP":
        return False
    c = a.calculations.get(revision=a.revision)
    row, values = basis(c)
    if not values.get("invoice") or not current_deadline(c):
        return False
    # Additional time is recorded once for this disputed invoice. Further
    # documented agreements use the voluntary extension command.
    return not notice or not any(r.get("kind") == "notice" for r in applicable(c, row))


def entry(req, **fields):
    return dict(**fields, by=req.member.user.username, at=timezone.now().isoformat())


def extend(req, a, c, d, notice=False):
    row, values = basis(c)
    old = current_deadline(c)
    ensure(old and str(d["through"]) > old, "请提供新的申请期限。")
    extra = {}
    if notice:
        ensure(key(d["upstream"]) == key(values["invoice"]), "请核对上下游账单和实际转通知依据。")
        local = d["case"]
        if local:
            downstream = (
                local.inspected.document if local.inspected_id else local.calculation.invoice
            )
            ensure(
                local.raised == d["received"]
                and key(local.reference) == key(d["request"])
                and key(d["downstream"]) == key(downstream.get("invoice", ""))
                and key(values["invoice"]) == key(downstream.get("upstream", "")),
                "请核对本机构下游异议、开票关联与收件日期。",
            )
        ensure(d["dual_role"], "请核实本公司在同一项费用上的双重身份。")
        ensure(
            values.get("issued")
            and values["issued"] <= str(d["received"])
            and d["received"] <= d["notified"] <= today(a),
            "请核对下游申请收件日期和实际转通知日。",
        )
        ensure(
            d["through"] >= offset(date.fromisoformat(old), 30),
            "按下游异议转通知追加时限需核实额外三十日。",
        )
        extra = dict(
            received=str(d["received"]),
            notified=str(d["notified"]),
            downstream=d["downstream"],
            request=d["request"],
            dual_role=d["dual_role"],
            case=local.pk if local else None,
            related=local.assessment_id if local else None,
        )
    addition = entry(
        req,
        kind="notice" if notice else "agreement",
        previous=old,
        through=str(d["through"]),
        evidence=d["evidence"],
        invoice=values["invoice"],
        inspection=row.edition if row else None,
        **extra,
    )
    revise(c, deadlines=[*c.deadlines, addition])


def excess(c, row):
    if row and row.held and row.document.get("currency") == c.snapshot["currency"]:
        already = sum(
            v or 0
            for v in row.claims.filter(answered__isnull=False).values_list("correction", flat=True)
        )
        return max(Decimal(0), Decimal(row.document.get("net") or 0) - c.net - already)
    return Decimal(0)


def filing_status(dispute):
    if not dispute.file_by:
        return "unverified"
    if dispute.filed:
        return "late" if dispute.filed > dispute.file_by else "on_time"
    if dispute.raised > dispute.file_by:
        return "receipt_late"
    return "unverified"


def receipt(board, a, c, d):
    from ..money import require_amount

    row, values = basis(c)
    filed = d["filed"]
    received = d["raised"]
    first = values.get("issued")
    # A suspect issue date must not silence a genuine request about a held bill.
    if row and row.held and (not first or first > str(received)):
        first = None
    if not row and not first:
        first = c.snapshot["end"]
    ensure(
        received <= today(a)
        and (not filed or filed <= received)
        and (not first or str(filed or received) >= first),
        "请核对申请日与计费、出账日期。",
    )
    amount = require_amount(d["amount"], a.currency)
    ensure(amount <= c.net + excess(c, row), "争议金额超过核定净额或同币种票面金额。")
    ensure(not a.disputes.filter(reference=d["reference"]).exists(), "该申请已登记。")
    deadline = current_deadline(c)
    board.add(
        FeeDispute,
        assessment=a,
        calculation=c,
        inspected=row,
        file_by=date.fromisoformat(deadline) if deadline else None,
        actor=board.req.member,
        previous=a.state,
        reply_by=offset(received, 30),
        **d,
    )
    revise(a, state="disputed")


def attempt(req, a, d):
    case = a.disputes.get(answered=None)
    ensure(case.raised <= d["attempted"] <= today(a), "办理日期在受理日之前或尚未发生。")
    record = dict(
        attempted=str(d["attempted"]),
        evidence=d["evidence"],
        deadline=str(case.reply_by),
    )
    ensure(
        not any(
            r["attempted"] == record["attempted"] and r["evidence"] == record["evidence"]
            for r in case.attempts
        ),
        "此次办理经过已登记。",
    )
    revise(case, attempts=[*case.attempts, entry(req, **record)])

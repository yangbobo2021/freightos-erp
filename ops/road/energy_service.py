# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reserve and prove both sides of an energy reconciliation before posting."""

from datetime import datetime
from decimal import Decimal

from django.db.models import F
from rest_framework.exceptions import ValidationError

from .. import charge_sources
from ..access import Conflict, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import canonical_digest, ensure
from ..controls.registers import independent
from . import energy as e
from .models import EnergyClaim, EnergyMatch, EnergyStatement, EnergyTicket


def path(r):
    return route(e.BOARD, r.pk)


def submit(board, d):
    facts, digest = e.calculate(board, d)
    if digest != d["snapshot"]:
        raise Conflict("来源或匹配结果已变化，请重新核对。")
    ensure(not facts["errors"], "仍有未匹配读数。")
    ensure(not facts["needs_review"] or d["deviation"], "请解释量差、里程或单位成本提示。")
    r = board.add(
        EnergyStatement,
        "FEN",
        fleet=d["fleet"],
        vendor=d["vendor"],
        start=d["start"],
        end=d["end"],
        invoice=d["invoice"],
        amount=d["amount"],
        currency=d["currency"],
        author=board.req.member,
        facts=facts,
        snapshot=digest,
        evidence=d["evidence"],
        deviation=d["deviation"],
    )
    tickets = []
    for row in facts["matched"]:
        m = board.add(
            EnergyMatch,
            statement=r,
            reading_id=row["reading"],
            currency=r.currency,
            amount=row["amount"],
            quantity=row["quantity"],
            distance=row["km"],
            at=datetime.fromisoformat(row["observed"]),
        )
        tickets.extend(
            EnergyTicket(workspace=board.ws, match=m, vendor=r.vendor, reference=ref)
            for ref in row["refs"]
        )
    EnergyTicket.objects.bulk_create(tickets)
    request_action(board.req, path(r), "fuel-review", r.number + " · 复核能源账单", urgent=False)
    return r


def reservations(r):
    return {
        (
            x.reading_id,
            x.amount,
            x.distance,
            x.quantity,
            x.at,
            tuple(sorted((v.vendor_id, v.reference) for v in x.tickets.all() if v.active)),
        )
        for x in r.matches.filter(active=True).prefetch_related("tickets")
    }


def verify(board, r):
    if canonical_digest(r.facts) != r.snapshot:
        raise Conflict("能源账单摘要不符。")
    d = dict(
        fleet=r.fleet,
        vendor=r.vendor,
        start=r.start,
        end=r.end,
        amount=r.amount,
        currency=r.currency,
        invoice=r.invoice,
        hours=r.facts["hours"],
        tolerance=Decimal(r.facts["tolerance"]),
    )
    try:
        facts, digest = e.calculate(board, d, r)
    except ValidationError as exc:
        raise Conflict("原始账单、读数或供应商有变化，须退回重算。") from exc
    if digest != r.snapshot:
        raise Conflict("费用或匹配结果已变化，请重新核对。")
    required = {
        (
            x["reading"],
            Decimal(x["amount"]),
            Decimal(x["km"]),
            Decimal(x["quantity"]),
            datetime.fromisoformat(x["observed"]),
            tuple(sorted((r.vendor_id, v) for v in x["refs"])),
        )
        for x in facts["matched"]
    }
    if required != reservations(r):
        raise Conflict("已占用的能源凭据不符。")


def release(r):
    EnergyTicket.objects.filter(match__statement=r, active=True).update(
        active=False, version=F("version") + 1
    )
    r.matches.filter(active=True).update(active=False, version=F("version") + 1)


def review(board, r, d):
    independent(board, r)
    ok = d["decision"] == "accept"
    if ok:
        verify(board, r)
    else:
        release(r)
    revise(
        r, state="approved" if ok else "rejected", reviewer=board.req.member, decision=d["evidence"]
    )
    resolve_action(board.req, path(r), "fuel-review", r.decision)


def post(board, r, d):
    verify(board, r)
    ensure(d["due"] >= r.end, "到期日应不早于账期结束日。")
    charge = charge_sources.issue(
        board,
        r,
        None,
        "AP",
        r.facts["vendor"],
        "车队能源 · " + r.number,
        r.currency,
        r.amount,
        r.invoice,
        d["due"],
        account=r.vendor,
    )
    revise(r, state="issued", charge=charge, issued_by=board.req.member, posting=d["evidence"])


def cancel(board, r, d):
    if r.charge_id:
        charge_sources.withdraw(board, r, r.charge, d["evidence"])
    release(r)
    revise(r, state="void", reason=d["evidence"])
    resolve_action(board.req, path(r), "fuel-review", r.reason)


def dispute(board, r, d):
    board.add(EnergyClaim, "FEQ", bill=r, author=board.req.member, state="open", **d)
    revise(r, state="disputed")
    revise(r.charge)
    request_action(board.req, path(r), "fuel-dispute", r.number + " · 处理能源账单异议")


def resolve(board, r, d):
    item = r.claims.get(state="open")
    independent(board, item)
    revise(item, reviewer=board.req.member, decision=d["evidence"], state=d["decision"])
    if d["decision"] == "cancel":
        cancel(board, r, d)
    else:
        revise(r, state="issued")
        revise(r.charge)
    resolve_action(board.req, path(r), "fuel-dispute", item.decision)

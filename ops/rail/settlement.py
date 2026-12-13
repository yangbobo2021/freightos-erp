# SPDX-FileCopyrightText: 2026 yangbobo2021
"""From reviewed calculations to operational receivables and payables."""

from decimal import Decimal

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .. import charge_sources
from ..access import Conflict, record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import canonical_digest, ensure
from ..controls.registers import independent
from ..money import formatted, require_amount
from . import statement as s
from .models import RailBill, RailDebit, RailDispute, RailPosting, RailVoucher

RESOLUTIONS = {"uphold": "维持账单|Uphold", "cancel": "按凭据撤销|Withdraw"}


def follow(board, r):
    path = route(s.SLUG, r.pk)
    resolve_action(board.req, path, "rail-bill", r.state)
    todo = {
        "draft": "核实铁路占用、抵扣与分摊",
        "approved": "登记铁路账单",
        "disputed": "核实铁路费用异议",
    }.get(r.state)
    if todo:
        request_action(
            board.req, path, "rail-bill", r.number + " · " + todo, urgent=r.state == "disputed"
        )


def submit(board, d):
    t = d["tariff"]
    data = s.calculate(d)
    if canonical_digest(data) != d["snapshot"]:
        raise Conflict("合同、收费范围或账单明细已变，请重新计算。")
    ensure(not data["warnings"] or d["explanation"], "请核对偏差、代付或异常并填写说明。")
    result = board.add(
        RailBill,
        "RBL",
        party=t.party,
        direction=t.direction,
        currency=t.currency,
        author=board.req.member,
        amount=Decimal(data["total"]),
        facts=data,
        **{k: v for k, v in d.items() if k not in ("extras", "items")},
    )
    for line in data["items"]:
        board.add(
            RailDebit,
            bill=result,
            stay_id=line["id"],
            amount=line["amount"],
            direction=t.direction,
            service=t.service,
        )
    for x in data["extras"]:
        board.add(
            RailVoucher,
            bill=result,
            direction=t.direction,
            issuer=x["issuer"],
            reference=x["reference"],
            line=x["line"],
        )
    follow(board, result)
    return result


def verify(r):
    ensure(canonical_digest(r.facts) == r.snapshot, "原始结算依据不符。")
    try:
        data = s.calculate(s.inputs(r), r)
    except ValidationError as exc:
        raise Conflict("收费依据或交接记录已变化，请退回后重算。") from exc
    if canonical_digest(data) != r.snapshot:
        raise Conflict("账期、日历或资料已变化，请退回重算。")
    rows = {
        x.stay_id: formatted(x.amount, r.currency)
        for x in r.items.filter(active=True, direction=r.direction, service=r.tariff.service)
    }
    vouchers = set(
        r.vouchers.filter(active=True, direction=r.direction).values_list(
            "issuer", "reference", "line"
        )
    )
    ensure(
        rows == {x["id"]: x["amount"] for x in data["items"]}
        and vouchers == {(x["issuer"], x["reference"], x["line"]) for x in data["extras"]}
        and r.amount == Decimal(data["total"])
        and r.party_id == r.tariff.party_id
        and r.currency == r.tariff.currency
        and r.direction == r.tariff.direction,
        "核对行、原始凭证或总额不符。",
    )
    return s.jobs(r)


def release(r):
    for item in (*r.items.filter(active=True), *r.vouchers.filter(active=True)):
        revise(item, active=False)


def review(board, r, d):
    independent(board, r)
    ok = d["decision"] == "accept"
    if ok:
        verify(r)
    else:
        release(r)
    revise(
        r, state="approved" if ok else "rejected", decision=d["evidence"], reviewer=board.req.member
    )
    follow(board, r)


def post(board, r, d):
    orders = verify(r)
    ensure(
        require_amount(d["amount"], r.currency, positive=False) == r.amount,
        "请按核准金额核对账单，差额须先确认更正。",
    )
    ensure(d["due"] >= r.end, "到期日早于结算期末。")
    ensure(
        not RailBill.objects.filter(
            party=r.party,
            direction=r.direction,
            state__in=("issued", "disputed"),
            invoice__iexact=d["invoice"],
        ).exists(),
        "此往来方账单已登记。",
    )
    total = Decimal(0)
    for part in r.facts["shares"]:
        value = Decimal(part["amount"])
        if not value:
            continue
        order = orders.get(part["order"])
        charge = charge_sources.issue(
            board,
            r,
            order.shipment if order else None,
            r.direction,
            r.facts["tariff"]["party"],
            "铁路站点费 · " + r.number + " · " + part["number"],
            r.currency,
            value,
            d["invoice"],
            d["due"],
            account=None if order else r.party,
        )
        board.add(RailPosting, bill=r, order=order, charge=charge)
        total += charge.amount
    ensure(total == r.amount, "铁路往来分录与应计总额不符。")
    revise(
        r,
        state="issued",
        invoice=d["invoice"],
        issued=timezone.now(),
        issued_by=board.req.member,
        posting=d["evidence"],
        due=d["due"],
    )
    follow(board, r)


def withdraw(board, r, d):
    for x in r.postings.select_related("charge__shipment"):
        ensure(
            not x.charge.hub_sources.filter(state__in=("review", "issued")).exists(),
            "请先核对原联运分账。",
        )
        charge_sources.withdraw(board, r, x.charge, d["evidence"])
    release(r)
    revise(r, state="void", reason=d["evidence"])
    follow(board, r)


def challenge(board, r, d):
    s.jobs(r)
    ensure(not r.disputes.filter(reference=d["reference"]).exists(), "异议凭据已经登记。")
    dispute = board.add(RailDispute, "RDS", author=board.req.member, state="open", bill=r, **d)
    record_event(board.req, dispute, "dispute", bill=r.number)
    revise(r, state="disputed")
    follow(board, r)


def resolve(board, r, d):
    dispute = r.disputes.get(state="open")
    independent(board, dispute)
    revise(dispute, state=d["decision"], decision=d["evidence"], reviewer=board.req.member)
    record_event(board.req, dispute, "resolve", state=dispute.state)
    if dispute.state == "cancel":
        withdraw(board, r, d)
    else:
        revise(r, state="issued")
        follow(board, r)

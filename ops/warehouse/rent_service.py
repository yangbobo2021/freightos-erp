# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reviewed rental terms, frozen statements and traceable supplemental charges."""

from decimal import Decimal

from django.utils import timezone

from .. import charge_sources
from ..access import Conflict, record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import canonical_digest, ensure
from ..controls.registers import independent
from ..money import require_amount
from . import common as c
from . import rent
from .models import StorageBill, StorageDispute, StorageRate, StorageTariff

DRAFT = ("draft", "approved")


def submit(board, d):
    cn = d["contract"]
    ensure(
        cn.start <= d["start"] <= d["end"] and (not cn.end or d["end"] <= cn.end),
        "请核对合同和费率起止日。",
    )
    rows = d.pop("items")
    require_amount(d["minimum"], d["currency"], positive=False)
    card = board.add(StorageTariff, "WSR", author=board.req.member, **d)
    for row in rows:
        rent.validate(cn, card.currency, row)
        board.add(StorageRate, tariff=card, **row)
    return card


def activate(board, r, d):
    independent(board, r)
    ok = d["decision"] == "accept"
    if ok:
        ensure(
            not r.contract.tariffs.filter(
                state="active", start__lte=r.end, end__gte=r.start
            ).exists(),
            "该协议已有相交的生效价表。",
        )
    revise(
        r, state="active" if ok else "rejected", decision=d["evidence"], reviewer=board.req.member
    )


def touch(board, cn, at):
    day = c.today(cn.warehouse, at)
    if day >= c.today(cn.warehouse):
        return
    for bill in StorageBill.objects.filter(
        tariff__contract=cn, current=True, recheck=False, end__gte=day
    ):
        revise(bill, recheck=True)
        record_event(board.req, bill, "late_warehouse_posting", day=day)
        request_action(
            board.req, route(rent.BILLS, bill.pk), "rent-late", bill.number + " · 核对新增仓储实绩"
        )


def blocked(r):
    return r.state == "disputed" or r.recheck


def validate_range(card, start, end, previous=None, exclude=None):
    active = StorageBill.objects.filter(
        tariff__contract=card.contract, start__lte=end, end__gte=start
    )
    if exclude:
        active = active.exclude(pk=exclude.pk)
    ensure(not active.filter(state__in=DRAFT).exists(), "该账期已有待开对账单。")
    prior = active.filter(current=True)
    if previous:
        ensure(
            previous.current
            and previous.state == "issued"
            and previous.tariff_id == card.pk
            and (previous.start, previous.end) == (start, end),
            "请从最近已登记的同一账期复算。",
        )
        prior = prior.exclude(pk=previous.pk)
    else:
        ensure(card.state == "active", "请先启用仓储价表。")
    ensure(not prior.exists(), "与已开账期重叠，请从原单核对补录。")


def calculate(card, start, end, previous=None, exclude=None):
    validate_range(card, start, end, previous, exclude)
    total, digest, data = rent.calculate(card, start, end)
    base = previous.total if previous else Decimal(0)
    amount = total - base
    snapshot = canonical_digest(digest, previous.pk if previous else None, str(base))
    return total, snapshot, data, amount


def prepare(board, d, previous=None):
    card = previous.tariff if previous else d["tariff"]
    start, end = (previous.start, previous.end) if previous else (d["start"], d["end"])
    total, snapshot, data, delta = calculate(card, start, end, previous)
    if snapshot != d["snapshot"]:
        raise Conflict("作业实绩或计费依据已变更，请重新计算。")
    if previous:
        ensure(previous.recheck or previous.facts != data, "当前账单没有变化。")
    r = board.add(
        StorageBill,
        "WBL",
        author=board.req.member,
        tariff=card,
        start=start,
        end=end,
        previous=previous,
        currency=card.currency,
        total=total,
        amount=delta,
        facts=data,
        snapshot=snapshot,
        evidence=d["evidence"],
    )
    request_action(
        board.req,
        route(rent.BILLS, r.pk),
        "rent-review",
        r.number + " · 复核仓储账单",
        urgent=False,
    )
    return r


def verify(r):
    total, snapshot, _, delta = calculate(r.tariff, r.start, r.end, r.previous, r)
    if snapshot != r.snapshot or r.total != total or delta != r.amount:
        raise Conflict("对账依据已变化，请退回原单并重新测算。")


def review(board, r, d):
    independent(board, r)
    ok = d["decision"] == "accept"
    if ok:
        verify(r)
    revise(
        r, state="approved" if ok else "rejected", decision=d["evidence"], reviewer=board.req.member
    )
    resolve_action(board.req, route(rent.BILLS, r.pk), "rent-review", d["evidence"])


def cancel(board, r, d):
    revise(r, state="void", reason=d["evidence"])
    resolve_action(board.req, route(rent.BILLS, r.pk), "rent-review", r.reason)


def issue(board, r, d):
    verify(r)
    due = d["due"]
    ensure(due >= r.end, "请核对到期日和账期。")
    owner = r.tariff.contract.owner
    if r.previous_id:
        prev = r.previous
        revise(prev, current=False, recheck=False)
        resolve_action(board.req, route(rent.BILLS, prev.pk), "rent-late", r.number)
        record_event(board.req, prev, "rent_adjusted", source=r.number)
    charge = None
    if r.amount:
        label = "仓储及作业" if not r.previous_id else ("仓储补收" if r.amount > 0 else "仓储退费")
        charge = charge_sources.issue(
            board,
            r,
            None,
            "AR" if r.amount > 0 else "AP",
            owner.name,
            f"{label} · {r.number}",
            r.currency,
            abs(r.amount),
            d["invoice"],
            due,
            account=owner,
        )
    revise(
        r,
        state="issued",
        current=True,
        charge=charge,
        invoice=d["invoice"],
        issued=timezone.now(),
        issued_by=board.req.member,
        due=due,
        posting=d["evidence"],
    )


def dispute(board, r, d):
    ensure(not r.adjustments.filter(state__in=DRAFT).exists(), "请先核实未开补差单。")
    board.add(StorageDispute, "WDS", bill=r, author=board.req.member, state="open", **d)
    revise(r, state="disputed")
    request_action(board.req, route(rent.BILLS, r.pk), "rent-dispute", r.number + " · 复核仓储异议")
    if r.charge:
        revise(r.charge)


def resolve(board, r, d):
    dispute = r.disputes.get(state="open")
    independent(board, dispute)
    revise(dispute, state=d["decision"], reviewer=board.req.member, decision=d["evidence"])
    changed = d["decision"] == "correct"
    revise(r, state="issued", recheck=r.recheck or changed)
    path = route(rent.BILLS, r.pk)
    resolve_action(board.req, path, "rent-dispute", d["evidence"])
    if r.charge:
        revise(r.charge)
    if changed:
        request_action(board.req, path, "rent-late", r.number + " · 核对修正计费依据")

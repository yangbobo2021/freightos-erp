# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Freeze the rated facts, reserve each invoice source and protect the resulting postings."""

from datetime import date
from decimal import Decimal
from statistics import median

from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .. import charge_sources
from ..access import Conflict, record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import canonical_digest, ensure
from ..controls.registers import independent
from ..money import distribute, formatted, require_amount
from ..records import ensure_open
from . import dispatch, haul_facts, quotation
from . import hauling as a
from .models import (
    RoadBill,
    RoadBillCheck,
    RoadDispute,
    RoadOrder,
    RoadPosting,
    RoadReceipt,
    RoadVoucher,
)

EXTRAS = {
    "toll": "通行|Toll",
    "ferry": "轮渡|Ferry",
    "terminal": "场站|Terminal",
    "chassis": "底盘|Chassis",
    "permit": "许可|Permit",
    "parking": "停车|Parking",
    "scale": "过磅|Scale",
    "clean": "清洗|Cleaning",
    "yard": "堆存|Storage",
    "other": "其他另议|Other approved service",
}
OPEN = ("draft", "approved")
POSTED = ("issued", "disputed")
TARGETS = ("issued", "approved", "draft", "disputed")


def path(r):
    return route(a.BILLS, r.pk)


def similar(card, run, order, total):
    q = RoadBill.objects.filter(
        workspace_id=run.workspace_id, tariff=card, state="issued", recheck=False
    ).exclude(run=run)
    if order:
        q = q.filter(
            order__loading_id=order.loading_id,
            order__unloading_id=order.unloading_id,
            order__kind=order.kind,
        )
    else:
        q = q.filter(
            run__origin_id=run.origin_id,
            run__destination_id=run.destination_id,
            run__shift__power__kind=run.shift.power.kind,
        )
    rows = list(q.order_by("-issued", "-pk").values_list("number", "amount")[:60])
    if len(rows) < 5:
        return dict(size=len(rows))
    amounts = [v for _, v in rows]
    typical = median(amounts)
    mad = median([abs(v - typical) for v in amounts])
    return dict(
        size=len(rows),
        middle=formatted(typical, card.currency),
        mad=formatted(mad, card.currency),
        unusual=abs(total - typical) > max(mad * 4, typical * Decimal(".25")),
        sources=[n for n, _ in rows],
    )


def decorate(data, extras):
    money = data["currency"]
    seen = set()
    total = Decimal(data["amount"])
    data["base"] = data["amount"]
    data["extras"] = []
    for raw in extras:
        x = raw.copy()
        pair = x["issuer"], x["reference"]
        ensure(pair not in seen, "附加费凭据重复。")
        seen.add(pair)
        charge = require_amount(x["amount"], money)
        x["amount"] = formatted(charge, money)
        total += charge
        data["extras"].append(x)
    require_amount(total, money, positive=False)
    data["amount"] = formatted(total, money)
    shares = data["shares"]
    for x, v in zip(
        shares, distribute(total, [Decimal(x["basis"]) for x in shares], money), strict=True
    ):
        x["amount"] = formatted(v, money)
    return total


def target(selection, order):
    return selection + ("-" + str(order.pk) if order else "")


def calculate(d, existing=None):
    run = d["run"]
    card, order, data, _ = quotation.calculate(d)
    direction = a.CHARGE_SIDES[card.side]
    scope = target(d["selection"], order)
    bills = run.bills.filter(scope=scope, state__in=TARGETS)
    vouchers = RoadVoucher.objects.filter(
        workspace_id=run.workspace_id, direction=direction, active=True
    )
    if existing:
        bills = bills.exclude(pk=existing.pk)
        vouchers = vouchers.exclude(bill=existing)
    ensure(not bills.exists(), "该范围已有有效公路结算单。")
    total = decorate(data, d["extras"])
    if data["extras"]:
        refs = Q()
        for x in data["extras"]:
            refs |= Q(issuer=x["issuer"], reference=x["reference"])
        ensure(
            not vouchers.filter(refs).exists(), "已有同收付方向凭据被占用，请核对出具方与凭证号。"
        )
    basis = existing.facts["history"] if existing else similar(card, run, order, total)
    data["history"] = basis
    if basis.get("unusual"):
        data["warnings"].append("与同价表、相同路线近期账单偏差较大，请核实金额及服务范围")
    return card, order, data, canonical_digest(data)


def validated(data):
    ensure(data["actual"] and not data["gaps"], "存在未核实的凭据、班次异常或非正式金额。")
    return require_amount(data["amount"], data["currency"])


def ensure_jobs(data, ws):
    ids = {x["id"]: x for x in data["shares"]}
    jobs = list(RoadOrder.objects.filter(workspace=ws, pk__in=ids).select_related("shipment"))
    ensure(len(jobs) == len(ids), "委托范围已变化。")
    for x in jobs:
        ensure(x.shipment_id == ids[x.pk]["shipment"], "核算单票已变化。")
        if x.shipment_id:
            ensure_open(x.shipment)
    return {x.pk: x for x in jobs}


def submit(board, d):
    card, order, data, digest = calculate(d)
    if d["snapshot"] != digest:
        raise Conflict("计价或查重依据发生变化，请重新测算。")
    amount = validated(data)
    ensure_jobs(data, board.ws)
    ensure(not data["warnings"] or d["review_note"], "存在计价偏差或异常，请说明复核依据。")
    direction = a.CHARGE_SIDES[card.side]
    r = board.add(
        RoadBill,
        "HTB",
        run=d["run"],
        order=order,
        tariff=card,
        scope=target(d["selection"], order),
        selection=d["selection"],
        author=board.req.member,
        direction=direction,
        amount=amount,
        currency=data["currency"],
        snapshot=digest,
        facts=data,
        review_note=d["review_note"],
        evidence=d["evidence"],
    )
    for x in data["extras"]:
        board.add(
            RoadVoucher, bill=r, issuer=x["issuer"], reference=x["reference"], direction=direction
        )
    request_action(board.req, path(r), "haul-review", r.number + " · 复核公路结算", urgent=False)
    return r


def verify(r):
    ensure(canonical_digest(r.facts) == r.snapshot, "结算依据摘要不符。")
    try:
        card, _, data, digest = calculate(
            dict(run=r.run, order=r.order, selection=r.selection, extras=r.facts["extras"]), r
        )
        total = validated(data)
    except ValidationError as e:
        raise Conflict("公路结算依据已变化，请退回并重新测算。") from e
    if digest != r.snapshot or total != r.amount or r.tariff_id != card.pk:
        raise Conflict("计价、凭据或实际服务已发生变化，请退回重算。")
    return ensure_jobs(data, r.workspace)


def release(r):
    for row in r.vouchers.filter(active=True):
        revise(row, active=False)


def review(board, r, d):
    independent(board, r)
    ok = d["decision"] == "accept"
    if ok:
        verify(r)
    else:
        release(r)
    revise(
        r, reviewer=board.req.member, state="approved" if ok else "rejected", decision=d["evidence"]
    )
    resolve_action(board.req, path(r), "haul-review", d["evidence"])


def issue(board, r, d):
    orders = verify(r)
    ensure(d["due"] >= date.fromisoformat(r.facts["date"]), "到期日早于服务日。")
    ensure(
        not RoadBill.objects.filter(
            workspace=board.ws,
            invoice__iexact=d["invoice"],
            direction=r.direction,
            tariff__party=r.tariff.party,
            state__in=POSTED,
        ).exists(),
        "该往来方和方向已有相同账单编号。",
    )
    accounts = []
    for s in r.facts["shares"]:
        order = orders[s["id"]]
        if not Decimal(s["amount"]):
            continue
        charge = charge_sources.issue(
            board,
            r,
            order.shipment,
            r.direction,
            r.facts["party"],
            "公路运输 · " + r.number + " · " + order.number,
            r.currency,
            s["amount"],
            d["invoice"],
            d["due"],
            account=None if order.shipment_id else r.tariff.party,
        )
        accounts.append(charge.amount)
        board.add(RoadPosting, bill=r, charge=charge, order=order)
    ensure(sum(accounts) == r.amount, "分录与结算应计金额不符。")
    revise(
        r,
        state="issued",
        issued=timezone.now(),
        issued_by=board.req.member,
        due=d["due"],
        invoice=d["invoice"],
        posting=d["evidence"],
    )


def notify(r):
    for x in r.advices.filter(withdrawn=None):
        revise(x)
    for x in r.postings.select_related("charge"):
        revise(x.charge)


def proof_changed(board, stop):
    affected = RoadBill.objects.filter(
        Q(order_id=stop.order_id) | Q(order=None),
        run_id=stop.run_id,
        state__in=POSTED,
        recheck=False,
    )
    for r in affected:
        revise(r, recheck=True)
        notify(r)
        record_event(board.req, r, "proof_changed", stop=stop.sequence)
        request_action(board.req, path(r), "haul-proof", r.number + " · 核对签收更正")


def confirm(board, r, d):
    independent(board, r)
    orders = {x["id"] for x in r.facts["shares"]}
    docs, gaps = haul_facts.documents(r.run, orders, dispatch.timeline(r.run), r.tariff)
    ensure(not gaps, "请先处理凭据审核或补齐正式材料。")
    original = {(v["sequence"], v["number"], v["version"]) for v in r.facts["proofs"]}
    affected = [
        v["number"] for v in docs if (v["sequence"], v["number"], v["version"]) not in original
    ]
    ensure(
        not RoadReceipt.objects.filter(
            workspace=board.ws, number__in=affected, author=board.req.member
        ).exists(),
        "请由未发起凭据更正的人员复核。",
    )
    board.add(RoadBillCheck, bill=r, reviewer=board.req.member, evidence=d["evidence"], proofs=docs)
    revise(r, recheck=False)
    notify(r)
    resolve_action(board.req, path(r), "haul-proof", d["evidence"])


def dispute(board, r, d):
    ensure(not r.disputes.filter(reference=d["reference"]).exists(), "该异议编号已登记。")
    board.add(RoadDispute, "HDS", bill=r, author=board.req.member, state="open", **d)
    revise(r, state="disputed")
    notify(r)
    request_action(board.req, path(r), "haul-dispute", r.number + " · 核对公路账单异议")


def cancel(board, r, d):
    for x in r.postings.select_related("charge__shipment"):
        ensure(
            not x.charge.hub_sources.filter(state__in=("review", "issued")).exists(),
            "已参与联运分账，请先核对对应分账凭证。",
        )
        charge_sources.withdraw(board, r, x.charge, d["evidence"])
    release(r)
    revise(r, state="void", reason=d["evidence"], recheck=False)
    notify(r)
    for key in ("haul-review", "haul-proof"):
        resolve_action(board.req, path(r), key, d["evidence"])


def resolve(board, r, d):
    item = r.disputes.get(state="open")
    independent(board, item)
    revise(item, state=d["decision"], decision=d["evidence"], reviewer=board.req.member)
    if d["decision"] == "cancel":
        cancel(board, r, d)
    else:
        revise(r, state="issued")
        notify(r)
    resolve_action(board.req, path(r), "haul-dispute", d["evidence"])

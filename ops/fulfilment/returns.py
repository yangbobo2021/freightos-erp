# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One return balance per dispatched carton line, including outstanding authorities."""

from collections import defaultdict
from decimal import Decimal

from django.utils import timezone

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import amount_text as num
from ..boards.freight import ensure
from ..controls.registers import independent
from ..dossiers.common import chronological
from ..money import cash, require_amount
from ..supply.catalog import check_units
from ..warehouse import common as c
from ..warehouse import ledger, lineage
from ..warehouse.identifiers import scan_stock
from . import service as f
from .models import RefundReview, ReturnGrade, ReturnIntake, ReturnItem, ReturnRequest

SLUG = "returns"
REFUNDS = "return-refunds"
STATES = {
    "draft": "待授权|Awaiting authorization",
    "approved": "待收货|Expected",
    "intake": "收货与处置|In progress",
    "refund": "待退款核对|Refund review",
    "exchange": "待补发|Exchange",
    "reship": "补发中|In transit",
    "done": "已结案|Closed",
    "rejected": "已拒绝|Denied",
    "void": "已撤销|Cancelled",
}
REMEDIES = {"refund": "退款|Refund", "exchange": "补发|Replace", "inspect": "仅回收|Collect only"}
CAUSES = {
    "change": "取消需求|No longer needed",
    "fault": "质量问题|Quality issue",
    "damage": "运输残损|Transit damage",
    "error": "错发|Incorrect item",
    "refused": "拒收|Refusal",
    "recall": "召回|Recall",
    "other": "其他|Other",
}
GRADES = {
    "restock": "A · 可售|A · Saleable",
    "rework": "B · 返修|B · Rework",
    "hold": "C · 隔离待核|C · Quarantine",
    "vendor": "D · 退供应方|D · Vendor return",
    "scrap": "E · 报废|E · Disposal",
}
FLAGS = {
    "thermal": "温控差异|Temperature",
    "damage": "残损|Damaged",
    "expired": "过期|Expired",
    "late": "超期|Late",
    "recall": "冻结|Recalled",
}
RESOLUTION = {
    "restock": "恢复可售|Restore",
    "vendor": "退供交接|Vendor handover",
    "scrap": "报废核销|Write off",
}
LIVE = ("draft", "approved", "intake")


def tasks(board, r):
    sync(board.req, r)


def sync(req, r):
    path = route(SLUG, r.pk)
    resolve_action(req, path, "returns", r.state)
    label = {
        "draft": "核准退货",
        "approved": "核对退回实物",
        "intake": "完成收货、处置与结案",
        "refund": "核对退款",
        "exchange": "安排补发",
    }.get(r.state)
    if label:
        request_action(
            req,
            path,
            "returns",
            r.number + " · " + label,
            due=r.due,
            urgent=r.state in ("intake", "refund"),
        )


def items(r):
    return r.items.select_related("line__position__lot__product", "line__carton").order_by("pk")


def receipts(r):
    return (
        ReturnIntake.objects.filter(item__request=r)
        .select_related("position__lot__product", "position__bin", "event__actor__user", "item")
        .order_by("pk")
    )


def grades(r):
    return (
        ReturnGrade.objects.filter(receipt__item__request=r)
        .select_related(
            "position__lot__product",
            "position__bin",
            "receipt",
            "event__actor__user",
            "final",
            "target__bin",
        )
        .order_by("pk")
    )


def balance(line):
    occupied = Decimal(0)
    for state, total, received in line.returns.values_list(
        "request__state", "quantity", "received"
    ):
        occupied += total if state in LIVE else received
    return line.packed - occupied


def apply(board, order, d):
    ensure(
        order and order.state in ("sent", "delivered") and order.dispatched_at,
        "请从已实际发出的出货单发起。",
    )
    cn = d["contract"]
    c.applicable(cn)
    ensure(
        cn.owner_id == order.contract.owner_id and cn.warehouse.kind != "bonded",
        "须为同货主的普通退货仓。",
    )
    ensure(
        d["due"] >= c.today(cn.warehouse) and (not cn.end or d["due"] <= cn.end),
        "退货期限与仓储协议不符。",
    )
    lines = d.pop("items")
    ensure(len({x["line"].pk for x in lines}) == len(lines), "请合并重复的箱内行。")
    for row in lines:
        line, n = row["line"], row["quantity"]
        ensure(
            line.carton.order_id == order.pk and line.carton.state == "sent" and line.position_id,
            "仅限本指令已出运的箱内明细。",
        )
        ensure(n <= balance(line), "退货申请超过实发可退余量。")
        check_units(line.position.lot.product, n)
    r = board.add(ReturnRequest, "RMA", order=order, author=board.req.member, **d)
    for row in lines:
        board.add(ReturnItem, request=r, **row)
    tasks(board, r)
    return SLUG, r


def decision(board, r, d):
    independent(board, r)
    accept = d["decision"] == "accept"
    if accept:
        c.applicable(r.contract)
        ensure(c.today(r.contract.warehouse) <= r.due, "授权已过期。")
        ensure(all(balance(row.line) >= 0 for row in items(r)), "累计授权超过实发数。")
    revise(
        r,
        state="approved" if accept else "rejected",
        decision=d["evidence"],
        reviewer=board.req.member,
    )
    tasks(board, r)


def intake(board, r, d):
    at, item, n, b = d["at"], d["item"], d["quantity"], d["bin"]
    chronological(at, r.order.dispatched_at)
    cn = r.contract
    today = c.today(cn.warehouse, at)
    ensure(
        not r.order.delivered_on or c.today(r.order.contract.warehouse, at) >= r.order.delivered_on,
        "请核对原单交付日与退货时刻。",
    )
    ensure(item.received + n <= item.quantity, "超过授权剩余数。")
    ensure(
        b.code == d["target"] and item.line.carton.number == d["carton"], "请核对原箱号与实收货位。"
    )
    src = item.line.position
    lot, p = src.lot, src.lot.product
    scan_stock(src, d["scan"])
    flags = []
    if p.temperature_min is not None:
        ensure(d["temperature"] is not None, "请登记温控实测值。")
        if not p.temperature_min <= d["temperature"] <= p.temperature_max:
            flags.append("thermal")
    if d["damaged"]:
        flags.append("damage")
    if today > r.due:
        flags.append("late")
    if lot.expiry and lot.expiry < today:
        flags.append("expired")
    if r.cause == "recall" or lot.restrictions_applied.filter(restriction__state="active").exists():
        flags.append("recall")
    ensure(not flags or d["note"], "异常退回须附说明。")
    event = ledger.begin(board, cn, "return", at, d["evidence"], SLUG, r)
    details = {k: getattr(lot, k) for k in ledger.TRACE}
    pos = ledger.accept(board, event, cn, p, b, n, details, condition="return", plate=d["plate"])
    receipt = board.add(
        ReturnIntake,
        "RTN",
        item=item,
        position=pos,
        event=event,
        scan=d["scan"],
        quantity=n,
        reference=d["reference"],
        temperature=d["temperature"],
        flags=flags,
        note=d["note"],
    )
    lineage.connect(board, SLUG, r, [lot], [pos.lot])
    revise(item, received=item.received + n)
    revise(r, state="intake")
    tasks(board, r)
    record_event(
        board.req,
        receipt,
        "received_return",
        quantity=n,
        source=r.number,
        scan=d["scan"],
        flags=flags,
    )


def releasable(lot, at):
    return (
        lot.state == "active"
        and lot.product.state == "active"
        and (
            not lot.expiry
            or (lot.expiry - c.today(lot.contract.warehouse, at)).days >= lot.contract.min_days
        )
    )


def assessment(receipt, at):
    p = receipt.position.lot.product
    req = receipt.item.request
    allowed = (
        releasable(receipt.position.lot, at)
        and not receipt.flags
        and req.cause not in ("recall", "damage", "fault")
    )
    history = ReturnGrade.objects.filter(
        receipt__item__request__contract=req.contract, receipt__position__lot__product=p
    ).exclude(receipt__item__request=req)
    scores = {g: Decimal("0.25") for g in GRADES}
    scores["hold"] += 1
    count = 0
    for cause, flags, grade in history.order_by("-pk").values_list(
        "receipt__item__request__cause", "receipt__flags", "grade"
    )[:150]:
        if cause == req.cause and set(flags) == set(receipt.flags):
            scores[grade] += 1
            count += 1
    if not allowed:
        scores.pop("restock")
    if not releasable(receipt.position.lot, at):
        scores.pop("rework")
    # No prior examples defaults to quarantine, never automatic release or disposal.
    top = max(scores, key=scores.get)
    return dict(
        grade=top,
        eligible=count,
        restock=allowed,
        weight=num(scores[top]),
        total=num(sum(scores.values())),
    )


def grade(board, r, d):
    at, x, n, b, out = d["at"], d["receipt"], d["quantity"], d["bin"], d["grade"]
    chronological(at, x.event.at)
    c.applicable(r.contract, at)
    ensure(x.event.actor_id != board.req.member.pk, "请由未参与本次点收的人员检验。")
    ensure(x.graded + n <= x.quantity, "超出本次实收待检数。")
    scan_stock(x.position, d["scan"])
    ensure(d["target"] == b.code, "请核对处置货位。")
    advice = assessment(x, at)
    if out == "restock":
        ensure(advice["restock"] and b.usage in ("reserve", "pick"), "异常退货请先隔离并核验。")
        state = "free"
    elif out == "rework":
        ensure(
            b.usage == "value" and releasable(x.position.lot, at),
            "请在加工位返修未冻结且效期合格的商品。",
        )
        state = "work"
    else:
        ensure(b.usage == "hold", "请先送往隔离位。")
        state = "hold"
    event = ledger.begin(board, r.contract, "inspect", at, d["evidence"], SLUG, r)
    pos = ledger.relocate(board, event, x.position, b, n, condition=state, plate=d["plate"])
    board.add(
        ReturnGrade,
        "RQ",
        receipt=x,
        position=pos,
        quantity=n,
        grade=out,
        eligible=d["eligible"],
        event=event,
        suggestion=advice,
        resolution="restock" if out == "restock" else "",
        target=pos if out == "restock" else None,
    )
    revise(x, graded=x.graded + n)


def dispose(board, r, d):
    x, at, b, res = d["grade"], d["at"], d["bin"], d["resolution"]
    chronological(at, x.event.at)
    ensure(
        not x.resolution and x.event.actor_id != board.req.member.pk,
        "须由另一位主管复核未处置的分级记录。",
    )
    scan_stock(x.position, d["scan"])
    ensure(
        x.quantity == d["quantity"] and x.position.bin.code == d["source"], "请核实处置数量与货位。"
    )
    ensure(
        x.grade in ("hold", "rework") or x.grade == res, "已判定退供或报废的货物请核对对应处置。"
    )
    target = None
    if res == "restock":
        c.applicable(r.contract, at)
        ensure(
            b
            and b.usage in ("reserve", "pick")
            and b.code == d["target"]
            and releasable(x.position.lot, at),
            "上架位置、冻结或效期不符合要求。",
        )
        event = ledger.begin(board, r.contract, "inspect", at, d["evidence"], SLUG, r)
        target = ledger.relocate(
            board, event, x.position, b, x.quantity, condition="free", plate=d["plate"]
        )
    else:
        ensure(not b and not d["target"] and not d["plate"], "实物出库不需要上架信息。")
        event = ledger.begin(board, r.contract, "dispose", at, d["evidence"], SLUG, r)
        ledger.withdraw(board, event, x.position, x.quantity)
    revise(x, resolution=res, trace=d["reference"], final=event, target=target)
    record_event(
        board.req, x, "resolve_return", reference=d["reference"], result=res, evidence=d["evidence"]
    )


def eligible(r):
    result = defaultdict(Decimal)
    for x in grades(r).filter(eligible=True):
        result[x.position.lot.product] += x.quantity
    return result


def finalize(board, r, d):
    ensure(not grades(r).filter(resolution="").exists(), "尚有分级实物未完成处置。")
    ensure(all(x.quantity == x.graded for x in receipts(r)), "请先检验全部实收商品。")
    short = any(item.received < item.quantity for item in items(r))
    if short:
        ensure(
            d["finding"]
            and r.author_id != board.req.member.pk
            and not receipts(r).filter(event__actor=board.req.member).exists(),
            "短收请由未申请且未收货的主管核实差异。",
        )
    result = r.remedy if r.remedy != "inspect" and eligible(r) else "done"
    revise(
        r,
        state=result,
        finalized=timezone.now(),
        finalizer=board.req.member,
        reason=d["evidence"],
        finding=d["finding"],
    )
    tasks(board, r)


def remaining(r):
    balances = eligible(r)
    for row in (
        f.Demand.objects.filter(order__exchange_for=r)
        .exclude(order__state="void")
        .select_related("product")
    ):
        balances[row.product] -= row.quantity
        ensure(balances[row.product] >= 0, "补发数量超额。")
    return [(p, n) for p, n in balances.items() if n]


def refresh_exchange(req, r):
    pending = r.replacements.exclude(state__in=("void", "delivered")).exists()
    state = "exchange" if remaining(r) else ("reship" if pending else "done")
    if r.state != state:
        revise(r, state=state)
        record_event(req, r, "replacement_status", state=state)
        sync(req, r)


def replace(board, r, d):
    old = r.order
    release = timezone.now()
    lines = [
        dict(
            product=p,
            quantity=n,
            line=str(i),
            batch="",
            serial="",
            zone="",
            min_days=0,
            cases=False,
            single=False,
        )
        for i, (p, n) in enumerate(remaining(r), 1)
    ]
    ensure(lines, "没有获准补发的商品。")
    order = f.create(
        board,
        dict(
            exchange_for=r,
            contract=d["contract"],
            reference=d["reference"],
            channel=old.channel,
            kind="replacement",
            priority=old.priority,
            recipient=old.recipient,
            destination=old.destination,
            address=old.address,
            carrier=d["carrier"],
            service=d["service"],
            release_after=release,
            due=d["due"],
            shipment=None,
            items=lines,
            evidence=d["evidence"],
        ),
    )
    record_event(board.req, order, "replacement", return_number=r.number, source=old.number)
    return f.OUT, order


def sale_ceiling(r):
    sale = r.order.sale
    if not sale:
        return None
    prices = defaultdict(Decimal)
    lines = (
        grades(r)
        .filter(eligible=True)
        .select_related("receipt__item__line__scan__step__claim__demand__sale_line")
    )
    for row in lines:
        sale_line = row.receipt.item.line.scan.step.claim.demand.sale_line
        ensure(
            sale_line
            and sale_line.order_id == sale.pk
            and sale_line.product_id == row.position.lot.product_id,
            "请核对原销售明细。",
        )
        prices[sale_line.pk] += row.quantity * sale_line.price
    eligible_value = sum((cash(n, sale.currency) for n in prices.values()), Decimal(0))
    total = sum(
        (cash(x.quantity * x.price, sale.currency) for x in sale.items.filter(state="active")),
        Decimal(0),
    )
    assigned = (
        RefundReview.objects.filter(request__order__sale=sale)
        .exclude(state__in=["declined", "void"])
        .exclude(request=r)
    )
    remainder = total - sum(assigned.values_list("amount", flat=True), Decimal(0))
    return max(Decimal(0), min(eligible_value, remainder))


def refund(board, r, d):
    basis = {str(p.pk): dict(sku=p.sku, quantity=num(n), uom=p.uom) for p, n in eligible(r).items()}
    ensure(basis, "没有获准退款的商品。")
    d["amount"] = require_amount(d["amount"], d["currency"])
    if r.order.sale_id:
        ensure(
            d["currency"] == r.order.sale.currency and d["amount"] <= sale_ceiling(r),
            "请按原销售币种与获准商品金额上限登记。",
        )
    review = board.add(RefundReview, "RFR", request=r, basis=basis, author=board.req.member, **d)
    record_event(board.req, review, "refund_requested", source=r.number)
    return REFUNDS, review


def confirm(board, review, d):
    independent(board, review)
    r = review.request
    ensure(
        r.state == "refund" and d["amount"] == review.amount and d["currency"] == review.currency,
        "请核对回执金额、币种和退货状态。",
    )
    chronological(d["at"], r.finalized)
    revise(
        review,
        state="done",
        reference=d["reference"],
        operator=board.req.member,
        receipt=d["evidence"],
        reconciled=d["at"],
    )
    revise(r, state="done")
    record_event(board.req, r, "refund_matched", source=review.number)
    tasks(board, r)

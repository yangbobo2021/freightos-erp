# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Order changes apply atomically only after two matching business acknowledgements."""

from decimal import Decimal

from django.utils import timezone

from ..access import record_event, revise
from ..boards.freight import ensure, priced
from .attention import changed_order
from .catalog import check_units
from .models import Dispatch, OrderLine, OrderRevision

PARTIES = {"buyer": "买方|Buyer", "seller": "供应方|Seller"}
KIND = {"purchase": "采购订单|Purchase order", "sale": "销售订单|Sales order"}
STATUS = {
    "review": "待确认|Awaiting responses",
    "confirmed": "已生效|Confirmed",
    "part": "履约中|In fulfilment",
    "fulfilled": "已交付|Fulfilled",
    "declined": "已拒绝|Declined",
    "cancelled": "已撤销|Cancelled",
}
PHASES = {
    "produced": "生产完工|Produced",
    "ready": "备妥|Ready",
    "handed": "工厂交接|Factory handover",
}
AGREEMENT = {"accepted": "接受|Accept", "declined": "拒绝|Decline"}
REVISION = {
    "pending": "待确认|Pending",
    "accepted": "已接受|Agreed",
    "declined": "已拒绝|Declined",
    "withdrawn": "撤回|Withdrawn",
}


def factory(line):
    reserved = delivered = loaded = Decimal(0)
    for entry in line.allocations.all():
        status = entry.dispatch.state
        if status == "void":
            continue
        if status == "reserved":
            reserved += entry.quantity
        else:
            loaded += entry.actual
            if status == "delivered":
                delivered += entry.actual
    return reserved, loaded, delivered


def balance(line):
    reserved, loaded, delivered = factory(line)
    for demand in line.demands.all():
        status = demand.order.state
        if status == "void":
            continue
        if status in ("sent", "delivered"):
            loaded += demand.quantity
            if status == "delivered":
                delivered += demand.quantity
        else:
            reserved += demand.quantity
    return reserved, loaded, delivered


def uncommitted(line):
    reserved, loaded, _ = balance(line)
    return max(Decimal(0), line.quantity - reserved - loaded)


def available(line):
    reserved, loaded, _ = factory(line)
    return min(uncommitted(line), max(Decimal(0), line.ready - reserved - loaded))


def committed(line):
    reserved, loaded, _ = balance(line)
    return max(line.produced, reserved + loaded)


def items(order):
    return (
        order.items.filter(state="active")
        .select_related("product")
        .prefetch_related("allocations__dispatch", "demands__order")
        .order_by("id")
    )


def refresh(order):
    rows = list(items(order))
    states = [(row, balance(row)) for row in rows]
    active = any(s[0] + s[1] > 0 for _, s in states)
    done = bool(states) and all(row.quantity == counts[2] for row, counts in states)
    status = "fulfilled" if done else "part" if active else "confirmed"
    revise(order, state=status)


def ensure_ready(order):
    ensure(
        order.state in ("confirmed", "part")
        and not order.revisions.filter(state="pending").exists(),
        "订单正在修订、未确认或已结束。",
    )
    ensure(order.owner.active and order.seller.active and order.buyer.active, "订单参与方已停用。")


def proposal(req, order, values, reason):
    ensure(order.placed <= values["ready"] <= values["due"], "请核对下单、备货和交付日期顺序。")
    if order.kind == "sale" and values["due"] < order.due:
        from ..warehouse.common import today

        for pending in order.releases.exclude(
            state__in=("sent", "delivered", "void")
        ).select_related("contract__warehouse"):
            ensure(
                today(pending.contract.warehouse, pending.due) <= values["due"],
                "新交期早于在办出货安排，请先核对出货指令。",
            )
    prior = {line.line: line for line in order.items.all()}
    rows = {}
    for item in values["items"]:
        product = item["product"]
        ensure(product.owner_id == order.owner_id, "订单行与商品货主不符。")
        ensure(item["line"] not in rows, "订单行号重复。")
        check_units(product, item["quantity"])
        before = prior.pop(item["line"], None)
        if before:
            ensure(before.product_id == product.pk, "原行号不能换货品，请另设行号。")
            ensure(committed(before) <= item["quantity"], "数量低于已生产或履约数量。")
            if any(balance(before)):
                ensure(before.price == item["price"], "已分配行不可直接调整单价。")
        total = priced(item["price"] * item["quantity"], order.currency)
        ensure(total < 10**13, "货值超出单行上限。")
        rows[item["line"]] = {
            "product": product.pk,
            "line": item["line"],
            "sku": product.sku,
            "name": product.name,
            "quantity": str(item["quantity"]),
            "price": str(item["price"]),
            "value": str(total),
        }
    ensure(not any(committed(r) for r in prior.values()), "已生产或履约的行不能删除。")
    seq = order.revisions.count() + 1
    revision = OrderRevision.objects.create(
        workspace=req.workspace,
        order=order,
        seq=seq,
        items=list(rows.values()),
        ready=values["ready"],
        due=values["due"],
        actor=req.member,
        reason=reason,
    )
    record_event(
        req, revision, "propose", order.number, seq=seq, ready=revision.ready, due=revision.due
    )
    changed_order(req, order, revision.items)
    return revision


def accept(req, order, revision):
    previous = {line.line: line for line in order.items.select_related("product")}
    for row in revision.items:
        product = order.owner.products.filter(pk=row["product"], state="active").first()
        ensure(product, "商品状态已变更，请核对订单。")
        prior = previous.pop(row["line"], None)
        fields = dict(
            quantity=Decimal(row["quantity"]), price=Decimal(row["price"]), state="active"
        )
        if prior:
            ensure(committed(prior) <= fields["quantity"], "生产进度发生变化，请核对行数量。")
            revise(prior, **fields)
        else:
            OrderLine.objects.create(
                workspace=req.workspace, order=order, line=row["line"], product=product, **fields
            )
    for removed in previous.values():
        ensure(not committed(removed), "存在已履约订单行。")
        revise(removed, state="removed")
    order.ready = revision.ready
    order.due = revision.due
    order.revision = revision.seq
    refresh(order)
    batches = Dispatch.objects.filter(
        items__line__order=order, state__in=("reserved", "loaded")
    ).distinct()
    for batch in batches:
        current = min(batch.items.values_list("line__order__due", flat=True))
        if current != batch.deadline:
            old = batch.deadline
            revise(batch, deadline=current)
            record_event(
                req,
                batch,
                "commitment",
                order=order.number,
                before=old,
                after=current,
                revision=revision.seq,
            )


def respond(req, order, d):
    rev = order.revisions.get(state="pending")
    actor = d["party"]
    response = {
        "decision": d["decision"],
        "reference": d["evidence"],
        "at": timezone.now().isoformat(),
        "by": req.user.username,
    }
    attr = f"{actor}_response"
    ensure(not getattr(rev, attr), "该方已反馈。")
    other = rev.seller_response if actor == "buyer" else rev.buyer_response
    ensure(
        not other or other["reference"] != response["reference"],
        "供需双方须分别提供独立的确认依据。",
    )
    if d["decision"] == "declined":
        state = "declined"
        if not order.revision:
            revise(order, state="declined")
    elif other:
        state = "accepted"
        accept(req, order, rev)
    else:
        state = "pending"
    revise(rev, state=state, **{attr: response})
    record_event(req, rev, "respond", order.number, party=actor, revision=rev.seq, **response)
    if order.state == "review" and state == "pending":
        revise(order)
    return rev

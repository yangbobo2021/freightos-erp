# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Preserve the booked amount, the observed amount, and release authority separately."""

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..controls.registers import independent
from . import common as c
from .models import RailObservation, RailVariance

SLUG = "rail-counts"
STATES = {
    "draft": "待核对|Pending",
    "recount": "重新清点|Recount",
    "approved": "已批准|Approved",
    "applied": "已交接|Applied",
}
DECISIONS = {"recount": "原点数作废并复点|Recount", "settle": "按实收处理差异|Accept discrepancy"}


def applied(order):
    return RailVariance.objects.filter(hop__plan__order=order, state="applied").first()


def report(board, train, d):
    hop = d.pop("hop")
    ensure(
        hop.train_id == train.pk and hop.state == "arrived" and hop.last.seq == train.current,
        "请核对已到站的承运段。",
    )
    previous = hop.variances.order_by("-pk").first()
    c.chronological(
        d["at"],
        max(
            train.last_at,
            previous.settled_at if previous and previous.settled_at else train.last_at,
        ),
    )
    pending = {x.lot.mark: x.lot for x in hop.loads.filter(state="moving").select_related("lot")}
    changed = False
    rows = []
    for v in d.pop("lines"):
        lot = pending.pop(v["mark"], None)
        ensure(lot, "货批标记不属本次交接或已重复。")
        ensure(
            bool(v["packages"]) == bool(v["weight"])
            and v["damaged"] <= min(lot.packages, v["packages"]),
            "请核对实收、可归属破损和重量。",
        )
        ensure(lot.box_id or not v["seal"], "非箱货没有箱封。")
        changed |= (
            v["packages"] != lot.packages
            or v["weight"] != lot.weight
            or v["damaged"] > 0
            or v["seal"] != lot.seal
        )
        rows.append(
            RailObservation(
                workspace=board.ws, lot=lot, **{k: x for k, x in v.items() if k != "mark"}
            )
        )
    ensure(not pending and changed, "须覆盖本次交接的所有货批，完全相符时可直接卸交。")
    item = board.add(RailVariance, "RVC", hop=hop, author=board.req.member, **d)
    for row in rows:
        row.variance = item
    RailObservation.objects.bulk_create(rows)
    record_event(board.req, item, "observe", train=train.number, reference=item.reference)
    request_action(
        board.req,
        route(SLUG, item.pk),
        "rail-variance",
        item.number + " · 核对实收差异",
        shipment=hop.plan.order.shipment,
    )
    revise(hop.plan.order)
    return SLUG, item


def review(board, r, d):
    independent(board, r)
    hop = r.hop
    ensure(hop.state == "arrived", "该段已处理。")
    c.chronological(d["at"], r.at)
    accept = d["decision"] == "settle"
    if accept:
        ensure(
            not hop.plan.hops.filter(seq__gt=hop.seq).exclude(state="void").exists(),
            "换装站差异须先恢复运单数量或更正后程安排，再复点。",
        )
        order = hop.plan.order
        ensure(
            not order.leg_id
            or not order.shipment.legs.filter(
                sequence__gt=order.leg.sequence, void_reason=""
            ).exists(),
            "仍有下游运输段，请先解决差异并对齐交接数量。",
        )
    revise(
        r,
        state="approved" if accept else "recount",
        reviewer=board.req.member,
        decision=d["evidence"],
        settled_at=d["at"],
        report=d["report"],
        outcome=d["decision"],
    )
    resolve_action(board.req, route(SLUG, r.pk), "rail-variance", r.decision)
    revise(hop.train)
    revise(hop.plan.order)


def validate(h, d):
    decision = h.variances.order_by("-pk").first()
    if not decision:
        return None, None
    ensure(
        decision.state in ("approved", "recount") and decision.settled_at <= d["at"],
        "请先独立核对实收差异或处理复点。",
    )
    if decision.state == "recount":
        return None, None
    items = list(decision.observations.select_related("lot__box"))
    boxes = {v.lot.box.code: v.seal for v in items if v.lot.box_id and v.seal}
    observed = {v["box"]: v["seal"] for v in d["seals"]}
    ensure(len(d["seals"]) == len(observed) and observed == boxes, "封志与差异处理决定不符。")
    ensure(
        sum(v.packages for v in items) == d["packages"]
        and sum(v.weight for v in items) == d["weight"],
        "请按已核实的实收数量卸交。",
    )
    return decision, dict(
        variance=decision.number, boxes=boxes, packages=d["packages"], weight=str(d["weight"])
    )

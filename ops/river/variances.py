# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Track actual custody separately from contractual quantities and claims."""

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import amount_text as num
from ..boards.freight import ensure
from ..controls.registers import independent
from . import common as c
from . import orders
from .models import RiverVariance

BOARD = "river-claims"
STATES = {
    "draft": "待交接复核|Pending review",
    "active": "按实测交接|Cleared for discharge",
    "rejected": "已退回|Rejected",
    "applied": "待索赔处理|Claim outstanding",
    "resolved": "已结案|Resolved",
}
OUTCOMES = {
    "settled": "赔付已核销|Claim settled",
    "returned": "寻回并另行交接|Recovered separately",
    "declined": "拒赔结案|Claim declined",
    "waived": "权利人确认免赔|Claim waived",
    "record": "按批示备案|Filed per instructions",
}


def actual(lot):
    latest = (
        RiverVariance.objects.filter(load__lot=lot, movement__isnull=False)
        .order_by("-movement__at", "-movement_id")
        .first()
    )
    return quantities(latest) if latest else (lot.packages, lot.gross, lot.seal)


def quantities(x):
    return x.packages, x.weight, x.seal


def snapshot(data):
    pieces, weight, seal = data
    return dict(packages=pieces, weight=num(weight), seal=seal)


def report(board, run, d):
    from . import movements as m

    call = m.setup(run, d)
    load = m.handled(call, False).filter(pk=d["load"].pk, state="loaded").first()
    ensure(load and load.loaded and d["at"] >= load.loaded, "与到站、装载时间或货批不符。")
    lot = load.lot
    order = lot.order
    ensure(
        order.state == "moving" and d["serial"] == load.vessel.serial and d["box"] == lot.code,
        "请核实在运委托、船号和箱号。",
    )
    orders.check_unit(lot)
    earlier = load.variances.order_by("-id").first()
    ensure(
        not earlier or earlier.state == "rejected" and d["at"] >= earlier.agreed,
        "已有未处理报告或报告时间倒序。",
    )
    pcs, kg, seal = actual(lot)
    count, weight, new = d["packages"], d["weight"], d["seal"]
    ensure(d["damage"] or (pcs, kg, seal) != (count, weight, new), "未发现货差或货损。")
    ensure(
        count <= pcs and lot.tare + lot.extras <= weight <= kg,
        "报告只处理短少或货损，请另行核查溢货、箱重或称重差异。",
    )
    ensure(bool(lot.code) or not new, "非箱货无箱封志。")
    if not orders.empty(order):
        ensure(bool(count) == (weight > lot.tare + lot.extras), "请核实实收件数和净货重量。")
        ensure(not lot.code or new, "请先取得重新施封依据并记录当前封志。")
        if not count:
            ensure(
                not load.hop.plan.hops.filter(seq__gt=load.hop.seq).exists(),
                "全损需先另行处理后续航段。",
            )
    item = board.add(
        RiverVariance,
        "IWQ",
        load=load,
        author=board.req.member,
        expected=snapshot((pcs, kg, seal)),
        **{k: d[k] for k in (*m.META, "packages", "weight", "seal", "damage", "custody")},
    )
    request_action(
        board.req,
        route(BOARD, item.pk),
        "river-variance",
        order.number + " · " + lot.mark + " 核实内河卸船差异",
        shipment=order.shipment,
    )
    revise(order)
    record_event(board.req, order, "variance_reported", reference=item.number, lot=lot.mark)
    return BOARD, item


def review(board, r, d):
    independent(board, r)
    accept = d["decision"] == "accept"
    c.actual(d["at"], r.at)
    load = r.load
    order = load.lot.order
    ensure(
        load.active and load.state == "loaded" and load.hop.last.state == "arrived",
        "请核实尚未交清的实货。",
    )
    if accept:
        ensure(d["claim"] and d["authority"], "请记录索赔或备案编号和处置授权。")
        ensure(snapshot(actual(load.lot)) == r.expected, "上一程交接资料有变化。")
    else:
        ensure(not d["claim"] and not d["authority"], "退回时不应同时下达放行指示。")
    revise(
        r,
        state="active" if accept else "rejected",
        agreed=d["at"],
        reviewer=board.req.member,
        decision=d["evidence"],
        authority=d["authority"],
        claim=d["claim"],
    )
    resolve_action(board.req, route(BOARD, r.pk), "river-variance", d["evidence"])
    revise(order)
    revise(load.hop.run)
    record_event(board.req, order, "variance_reviewed", reference=r.number, decision=d["decision"])


def discharge(item, at):
    case = item.variances.order_by("-id").first()
    if not case:
        return None
    ensure(case.agreed and case.agreed <= at, "差异未获复核或卸船时间早于复核。")
    if case.state == "rejected":
        return None
    ensure(
        case.state == "active" and snapshot(actual(item.lot)) == case.expected, "请先核实货差处置。"
    )
    return case


def apply(board, case, event):
    order = case.load.lot.order
    revise(case, state="applied", movement=event)
    request_action(
        board.req,
        route(BOARD, case.pk),
        "river-claim",
        order.number + " · " + case.claim + " 跟踪内河货差处置",
        shipment=order.shipment,
    )
    record_event(board.req, case, "variance_handled", movement=event.number, claim=case.claim)


def settle(board, r, d):
    c.actual(d["at"], r.movement.at)
    revise(
        r,
        state="resolved",
        resolved=d["at"],
        closing=d["reference"],
        resolution=d["evidence"],
        outcome=d["outcome"],
        closed_by=board.req.member,
    )
    resolve_action(board.req, route(BOARD, r.pk), "river-claim", d["evidence"])
    record_event(
        board.req, r.load.lot.order, "claim_closed", reference=r.number, outcome=d["outcome"]
    )


def receipt(lot):
    return [
        dict(
            report=x.number,
            claim=x.claim,
            before=x.expected,
            after=snapshot(quantities(x)),
            damage=x.damage,
            movement=x.movement.number,
            authority=x.authority,
        )
        for x in RiverVariance.objects.filter(load__lot=lot, movement__isnull=False)
        .select_related("movement")
        .order_by("movement__at", "movement_id")
    ]


def allow_close(orders):
    ensure(
        not RiverVariance.objects.filter(
            load__lot__order__in=orders, state__in=("draft", "active", "applied")
        ).exists(),
        "请先跟进驳运货差并办理结案。",
    )

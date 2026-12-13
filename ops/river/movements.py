# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Physical handover and leg updates, keyed by a particular call and cargo lot."""

from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from ..access import record_event, revise
from ..advance.guards import guard as advance
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import amount_text as num
from ..boards.freight import ensure
from ..controls.service import guard as screen
from ..models import Stage
from ..transit.process import guard as transit
from . import common as c
from . import fleet, notices, orders, quays, rotations, variances
from .models import RiverCall, RiverLoad, RiverMovement, RiverVoyage

KINDS = {
    "arrive": "靠泊|Alongside",
    "load": "装船|Loaded",
    "unload": "卸船|Discharged",
    "depart": "离泊|Departed",
}
META = ("at", "counterparty", "reference", "evidence")


def active_call(r):
    return rotations.current(r).exclude(state="departed").first()


def handled(x, loading):
    side = "first" if loading else "last"
    return (
        RiverLoad.objects.filter(active=True, **{"hop__" + side: x})
        .select_related(
            "lot__order__shipment",
            "lot__order__leg",
            "lot__order__operator",
            "lot__box",
            "lot__owner",
            "vessel",
            "hop__plan",
        )
        .order_by("id")
    )


def history(r):
    return r.movements.select_related(
        "actor__user", "load__lot__order", "call__terminal", "load__vessel"
    ).order_by("-at", "-pk")


def window(x, at):
    ensure(x.start <= at <= x.end, "本次实绩超出码头受理范围，请核实最新时段。")


def setup(r, d, arriving=False):
    from .changes import open_run

    open_run(r)
    ensure(
        not r.changes.filter(state="active", accepted__gt=d["at"]).exists(), "实绩早于改泊回执。"
    )
    x = active_call(r)
    ensure(x and x.seq == d["seq"] and x.visit == d["visit"], "请核实当前站序与码头访问号。")
    ensure(x.state == ("accepted" if arriving else "arrived"), "请按顺序登记各站靠离泊。")
    at = d["at"]
    latest = r.movements.order_by("-at", "-pk").first()
    c.actual(at, latest.at if latest else r.requested)
    window(x, at)
    quays.available(x.window)
    day = c.local(x.terminal, at).date()
    fleet.usable_set(r.formation, day, day)
    return x


def event(board, r, x, kind, d, load=None, **facts):
    e = board.add(
        RiverMovement,
        "IWE",
        run=r,
        call=x,
        load=load,
        actor=board.req.member,
        kind=kind,
        **{key: d[key] for key in META},
        facts=dict(visit=x.visit, **facts),
    )
    record_event(
        board.req,
        e,
        kind,
        rotation=r.number,
        seq=x.seq,
        load=load.pk if load else None,
        reference=e.reference,
    )
    return e


def arrive(board, r, d):
    x = setup(r, d, True)
    at = d["at"]
    ensure(d["lead"] == r.formation.lead.serial, "主船登记号不符。")
    ensure(
        not r.logs.filter(revision=r.revision, kind="accept", at__gt=at).exists(),
        "尚未取得全部受理回执。",
    )
    clashes = RiverCall.objects.filter(
        terminal=x.terminal, window__berth=x.window.berth, arrived__lte=at
    ).filter(Q(departed__isnull=True) | Q(departed__gt=at))
    ensure(not clashes.exists(), "同一泊位仍有实绩占用。")
    if x.seq == 1:
        fleet_ids = r.formation.members.values("vessel_id")
        others = RiverVoyage.objects.filter(
            workspace=board.ws, formation__members__vessel_id__in=fleet_ids
        ).exclude(pk=r.pk)
        ensure(not others.filter(state="moving").exists(), "船组仍有成员在执行其他航次。")
        ensure(
            not others.filter(state="booked", start__lt=r.start).exists(),
            "请先处理船舶的前序航次。",
        )
        ensure(
            not others.filter(state="done", calls__departed__gt=at).exists(),
            "船舶前项实绩晚于此次报到。",
        )
    revise(x, arrived=at, state="arrived")
    revise(r, state="moving")
    event(board, r, x, "arrive", d, lead=d["lead"])


def pre_load(item, at):
    order = item.lot.order
    ensure(not order.recoveries.filter(state="draft").exists(), "请先处理待审甩载或误接。")
    rescue = getattr(item.hop.plan, "rescue", None)
    if rescue and item.hop.seq == 1:
        ensure(
            max(rescue.ready, rescue.booked) <= at
            and item.hop.first.terminal_id == rescue.terminal_id,
            "改配确认、接管时间或中转地点不符。",
        )
    ensure(
        order.state in ("planned", "moving") and at >= max(order.ready, order.confirmed),
        "尚未到委托就绪时间或委托未配载。",
    )
    if item.hop.seq > 1:
        prev = (
            RiverLoad.objects.filter(
                hop__plan=item.hop.plan, hop__seq=item.hop.seq - 1, lot=item.lot, active=True
            )
            .select_related("hop__last__terminal")
            .first()
        )
        ensure(
            prev
            and prev.unloaded
            and prev.state == "unloaded"
            and prev.hop.last.terminal_id == item.hop.first.terminal_id
            and prev.unloaded + timedelta(minutes=prev.hop.last.terminal.transfer) <= at,
            "前程尚未卸交或未满足转驳时间。",
        )
    if not order.shipment_id:
        return
    j = order.shipment
    ensure(
        j.stage in (Stage.BOOKED, Stage.LOADED, Stage.CLEARED, Stage.DEPARTED), "请先核实单票承运。"
    )
    ensure(
        not j.milestones.filter(occurred_on__gt=timezone.localdate(at)).exists(),
        "实际装船早于单票进度。",
    )
    if order.leg_id and order.leg.sequence > 1:
        prev = j.legs.get(void_reason="", sequence=order.leg.sequence - 1)
        ensure(prev.arrived_at and prev.arrived_at <= at, "前段货物尚未交接。")
    screen(j, day=timezone.localdate(at))
    advance(j, "load", at)


def measured(lot):
    return variances.actual(lot)


def exchange(board, r, d, loading=True):
    x = setup(r, d)
    item = handled(x, loading).filter(pk=d["load"].pk).first()
    ensure(item and item.state == ("reserved" if loading else "loaded"), "挂靠与待办货批不符。")
    lot = item.lot
    order = lot.order
    at = d["at"]
    ensure(d["serial"] == item.vessel.serial and lot.code == d["box"], "实船或箱号不符。")
    orders.check_unit(lot)
    case = None if loading else variances.discharge(item, at)
    expected = variances.quantities(case) if case else measured(lot)
    ensure(
        (d["packages"], d["weight"], d["seal"]) == expected,
        "件数、含箱重量或封志不符，请先处理差异。",
    )
    if loading:
        pre_load(item, at)
    else:
        ensure(item.loaded and at >= item.loaded and order.state == "moving", "尚未装船发运。")
    notices.handle(board, item, "collect" if loading else "deliver", d)
    revise(
        item,
        **({"state": "loaded", "loaded": at} if loading else {"state": "unloaded", "unloaded": at}),
    )
    e = event(
        board,
        r,
        x,
        "load" if loading else "unload",
        d,
        load=item,
        serial=item.vessel.serial,
        mark=lot.mark,
        packages=d["packages"],
        weight=num(d["weight"]),
        box=lot.code,
        seal=d["seal"],
    )
    if case:
        variances.apply(board, case, e)
    if not loading and not item.hop.loads.filter(active=True).exclude(state="unloaded").exists():
        finish(board, item, e)
    else:
        revise(order)
    record_event(board.req, order, e.kind, receipt=e.number, run=r.number, mark=lot.mark)


def finish(board, item, e):
    plan = item.hop.plan
    order = item.lot.order
    if plan.hops.filter(seq__gt=item.hop.seq, loads__active=True).exists():
        revise(order)
        return
    at = e.at
    ensure(
        not RiverLoad.objects.filter(hop__plan=plan, active=True)
        .exclude(state="unloaded")
        .exists(),
        "本委托仍有未交接货物。",
    )
    if order.shipment_id:
        j = order.shipment
        if not order.leg_id or order.leg.destination == j.destination:
            advance(j, "arrive", at)
            transit(j, "arrive", at)
    revise(plan, state="done")
    revise(order, state="arrived")
    if order.leg_id and not orders.siblings(order).exclude(state__in=("arrived", "done")).exists():
        leg = order.leg
        last = (
            RiverMovement.objects.filter(
                kind="unload", load__active=True, load__lot__order__in=orders.siblings(order)
            )
            .order_by("-at", "-pk")
            .first()
        )
        ensure(
            leg.departed_at and not leg.arrived_at and last.at >= leg.departed_at,
            "联运段到达实绩不符。",
        )
        revise(
            leg,
            arrived_at=last.at,
            arrived_by=last.actor,
            arrival_evidence=last.number + " · " + last.reference,
        )
        record_event(board.req, leg, "arrive", j.number, at=last.at, receipt=last.number)
        revise(j)
    resolve_action(board.req, route(c.ORDERS, order.pk), "river-risk", "已完成卸货")
    request_action(
        board.req,
        route(c.ORDERS, order.pk),
        "river-receipt",
        order.number + " · 办理驳运交接签收",
        shipment=order.shipment,
    )


def start(board, item, e):
    order = item.lot.order
    if order.shipment_id:
        j = order.shipment
        ensure(
            j.stage == Stage.DEPARTED
            and j.milestones.filter(
                stage=Stage.DEPARTED, occurred_on__lte=timezone.localdate(e.at)
            ).exists(),
            j.number + " · 请先核实单票启运和实际日期。",
        )
        screen(j, day=timezone.localdate(e.at))
        advance(j, "depart", e.at)
        transit(j, "depart", e.at)
        if order.leg_id and item.hop.seq == 1:
            leg = order.leg
            ensure(not leg.arrived_at, "已交接运输段不能再次启运。")
            if not leg.departed_at or e.at < leg.departed_at:
                revise(
                    leg,
                    departed_at=e.at,
                    departed_by=board.req.member,
                    dispatch_evidence=e.number + " · " + e.reference,
                )
                record_event(board.req, leg, "depart", j.number, at=e.at, receipt=e.number)
                revise(j)
    revise(order, state="moving")
    record_event(board.req, order, "depart", receipt=e.number)


def depart(board, r, d):
    x = setup(r, d)
    ensure(
        d["lead"] == r.formation.lead.serial and d["at"] > x.arrived, "主船登记号或离泊时间不符。"
    )
    ensure(not handled(x, False).exclude(state="unloaded").exists(), "本站尚有待卸货批。")
    shipments = list(handled(x, True))
    ensure(all(i.state == "loaded" for i in shipments), "本站尚有未装货批。")
    ensure(
        not RiverCall.objects.filter(
            terminal=x.terminal,
            window__berth=x.window.berth,
            arrived__lt=d["at"],
            arrived__gte=x.arrived,
        )
        .exclude(pk=x.pk)
        .exists(),
        "实际泊位存在交叠。",
    )
    e = event(board, r, x, "depart", d, lead=d["lead"])
    for item in {i.lot.order_id: i for i in shipments}.values():
        start(board, item, e)
    revise(x, state="departed", departed=d["at"], held=False)
    if not active_call(r):
        ensure(
            not RiverLoad.objects.filter(hop__run=r, active=True)
            .exclude(state="unloaded")
            .exists(),
            "仍有在船货物。",
        )
        revise(r, state="done")
    quays.update(board, r)

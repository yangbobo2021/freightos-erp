# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reconstruct chargeable visits from actual movements, separate from legal payment responsibility."""

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from math import ceil

from django.utils import timezone

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import amount_text, canonical_digest, ensure
from ..controls.registers import independent
from ..records import ensure_open
from . import common as c
from .models import (
    RailCall,
    RailCoverage,
    RailIncidentHop,
    RailLoad,
    RailStay,
    RailStayRelease,
    RailStayShare,
)

SLUG = "rail-stays"
PURPOSES = {
    "load": "装车|Loading",
    "unload": "卸车|Unloading",
    "wait": "途中停留|In transit",
    "empty": "空车留置|Empty car",
}
STATES = {
    "open": "在站计时|Tracking",
    "review": "待核交还|Verify release",
    "closed": "已核交还|Released",
    "void": "已撤销|Void",
}
END_STATES = {
    "draft": "待复核|In review",
    "active": "已确认|Verified",
    "rejected": "已退回|Returned",
    "void": "已撤销|Void",
}
INTAKE = ("arrival", "departure", "receive", "detach")
FIXED = (
    "reference",
    "purpose",
    "identity",
    "event_id",
    "operator_id",
    "entered",
    "placed",
    "ordered",
    "constructive",
    "notified",
    "notification",
    "interchange",
    "eta",
    "care",
    "location",
    "region",
    "evidence",
    "station_id",
    "box_id",
    "wagon_id",
    "call_id",
)


def start_station(event):
    return event.origin if event.kind == "departure" else event.station


def current_call(event):
    if event.kind in ("receive", "detach"):
        return None
    stop = (
        RailCall.objects.filter(
            workspace_id=event.workspace_id,
            train__number=event.details["train"],
            seq=event.details["stop"],
            station=start_station(event),
        )
        .select_related("train__carrier")
        .first()
    )
    ensure(
        stop and event.at == (stop.outbound if event.kind == "departure" else stop.inbound),
        "请核对车站及实际交接时刻。",
    )
    return stop


def context(event, purpose):
    expected = {
        "load": ("departure",),
        "unload": ("arrival",),
        "wait": ("arrival",),
        "empty": ("receive", "detach"),
    }[purpose]
    ensure(event.kind in expected, "装车选发车实绩，卸车和途中停留选到站，空车留置选接管或摘下。")
    call = current_call(event)
    return start_station(event), call


def vehicles(event, call, purpose):
    from django.db.models import Q

    scope = RailLoad.objects.filter(workspace_id=event.workspace_id).exclude(state="void")
    on_train = Q(slot__train_id=call.train_id, slot__wagon_id=event.wagon_id)
    test = dict(
        load=Q(hop__first=call),
        unload=Q(hop__last=call),
        wait=Q(hop__first__seq__lt=call.seq, hop__last__seq__gt=call.seq),
    )[purpose]
    # A split preserves the affected bookings, even when they now point at the relief service.
    old = set()
    if purpose != "unload":
        prior = RailIncidentHop.objects.filter(
            first__train_id=call.train_id, issue__kind="split", issue__call__seq__gte=call.seq
        ).select_related("first")
        slots = set(event.wagon.slots.filter(train_id=call.train_id).values_list("pk", flat=True))
        for record in prior:
            if (record.first_id == call.pk) == (purpose == "load") and record.first.seq <= call.seq:
                old.update(
                    v["id"]
                    for v in record.allocations
                    if v["wagon"] == event.wagon.serial and v["slot"] in slots
                )
    return list(
        scope.filter((on_train & test) | Q(pk__in=old))
        .filter(hop__loaded_at__lte=event.at)
        .select_related("lot__box", "lot__order__shipment__customer", "hop")
        .order_by("pk")
    )


def manifest(event, call, purpose, box):
    if purpose == "empty":
        ensure(box is None, "空车不能关联货箱。")
        return [], {}
    loads = vehicles(event, call, purpose)
    if box:
        ensure(not box.returned, "已归还的货箱请核实历史交接。")
        loads = [x for x in loads if x.lot.box_id == box.pk]
    ensure(loads, "该回执下没有相符的货批或箱。")
    proofs = {
        v.load_id: v.note
        for v in RailCoverage.objects.filter(
            load_id__in=[x.pk for x in loads], active=True, note__state="accepted"
        ).select_related("note")
    }
    ensure(len(proofs) == len(loads), "请核实各批实际承运运单。")
    rows = []
    amounts = defaultdict(lambda: [Decimal(0), 0])
    for x in loads:
        n = proofs[x.pk]
        lot = x.lot
        order = lot.order
        job = order.shipment
        ensure_open(job)
        amounts[order.pk][0] += lot.gross
        amounts[order.pk][1] += lot.packages
        rows.append(
            dict(
                load=x.pk,
                order=order.number,
                job=job.number,
                id=order.pk,
                shipment=job.pk,
                customer=job.customer_id,
                consignor=n.facts["shipper"],
                consignee=n.facts["consignee"],
                mark=lot.mark,
                box=lot.box.code if lot.box_id else "",
                packages=lot.packages,
                weight=amount_text(lot.gross),
                goods=sorted({k["goods"] for k in n.facts["cargo"] if k["mark"] == lot.mark}),
                note=n.number,
                bill=n.reference,
                issued=str(n.issued),
                origin=n.facts["origin"]["code"],
                origin_name=n.facts["origin"]["name"],
                loaded=x.hop.loaded_at.isoformat(),
                digest=n.digest,
            )
        )
    return rows, amounts


def boundary(r):
    seq = r.wagon.events
    if r.purpose == "load":
        prior = (
            seq.filter(pk__lt=r.event_id, kind__in=("arrival", "receive"), station=r.station)
            .order_by("-pk")
            .first()
        )
        ensure(prior, "缺少本站接车实绩。")
        return prior.at, r.event.at
    if r.box_id and r.purpose == "unload":
        return r.event.at, None
    ends = ("release", "departure", "couple") if r.purpose == "empty" else ("release", "departure")
    last = seq.filter(pk__gt=r.event_id, kind__in=ends).order_by("pk").first()
    return r.event.at, last.at if last else None


def chronology(r, until=None):
    a, b = boundary(r)
    c.chronological(r.placed, a)
    if r.interchange:
        ensure(r.interchange <= r.placed, "末次承运交接晚于实际送达。")
    if r.constructive:
        ensure(r.notified and r.notification, "请填写通知时间和凭证。")
        ensure(
            a <= r.constructive <= r.notified <= r.placed, "请核对到站、待送、通知、实际送达先后。"
        )
        ensure(not r.ordered or r.notified <= r.ordered <= r.placed, "请核对调入请求时刻。")
    else:
        ensure(
            not r.notified and not r.notification and not r.ordered, "待送通知或调入须有待送记录。"
        )
    ensure(not b or (until or r.placed) <= b, "送达或交还晚于下一次设备移动或交还。")
    if r.purpose == "load":
        ensure(
            all(r.placed <= datetime.fromisoformat(item["loaded"]) for item in r.facts["cargo"]),
            "实际送达晚于装车。",
        )
    if r.purpose == "unload" and not r.box_id:
        ids = [x["load"] for x in r.facts["cargo"]]
        ensure(
            not RailLoad.objects.filter(pk__in=ids, hop__unloaded_at__lt=r.placed).exists(),
            "整车送达晚于卸车。",
        )
    if until:
        ensure(
            not r.waivers.filter(state__in=("draft", "active"), end__gt=until).exists(),
            "交还时间早于停计结束，请核实停计依据。",
        )
        c.chronological(until, r.placed)
        ensure(
            until > r.entered and until - r.entered <= timedelta(days=3660), "请核对在站起止时间。"
        )
        if r.purpose in ("unload", "load"):
            ids = [lot["load"] for lot in r.facts["cargo"]]
            times = {
                "hop__unloaded_at__lte" if r.purpose == "unload" else "hop__loaded_at__lte": until
            }
            ensure(
                RailLoad.objects.filter(pk__in=ids, **times).count() == len(ids),
                "交还前须核实全部装卸实绩。",
            )


def elapsed(begin, end):
    span = end.astimezone(UTC) - begin.astimezone(UTC)
    return ceil(span / timedelta(minutes=1))


def forecast(r):
    history = RailStay.objects.filter(
        workspace_id=r.workspace_id,
        station=r.station,
        purpose=r.purpose,
        state="closed",
        ended__lte=r.placed,
        box__isnull=r.box_id is None,
        wagon__kind=r.wagon.kind,
        operator=r.operator,
    )
    samples = []
    seen = set()
    for v in history.order_by("-ended", "-pk").values("call_id", "number", "placed", "ended")[:400]:
        if v["call_id"] is not None:
            if v["call_id"] in seen:
                continue
            seen.add(v["call_id"])
        samples.append([v["number"], elapsed(v["placed"], v["ended"])])
        if len(samples) == 90:
            break
    if len(samples) < 5:
        return dict(count=len(samples))
    minutes = sorted(s[1] for s in samples)
    p80 = minutes[ceil(len(minutes) * 0.8) - 1]
    return dict(
        count=len(samples),
        median=minutes[ceil(len(minutes) * 0.5) - 1],
        p80=p80,
        watch=(r.placed.astimezone(UTC) + timedelta(minutes=p80)).isoformat(),
        sources=samples,
    )


def checksum(r):
    attrs = [getattr(r, k) for k in FIXED]
    return canonical_digest(
        *[v.astimezone(UTC).isoformat() if isinstance(v, datetime) else v for v in attrs], r.facts
    )


def monitor(board, r):
    path = route(SLUG, r.pk)
    resolve_action(board.req, path, "rail-stay", r.state)
    if r.state in ("open", "review"):
        pending = r.state == "review"
        clock = r.forecast.get("watch")
        due = (
            timezone.localdate()
            if pending or not clock
            else c.local(r.station, datetime.fromisoformat(clock)).date()
        )
        text = "核实交还凭证" if pending else "跟进在站交还"
        request_action(
            board.req,
            path,
            "rail-stay",
            r.number + " · " + text,
            due=due,
            urgent=pending or due <= timezone.localdate(),
        )


def open_stay(board, d):
    event = d["event"]
    wagon = event.wagon
    box = d["box"]
    station, call = context(event, d["purpose"])
    identity = "box:" + box.code if box else "wagon:" + str(wagon.pk)
    operator = d["operator"]
    ensure(operator.active and station, "请核对站点及责任企业。")
    entered = d["constructive"] or d["placed"]
    existing = RailStay.objects.filter(workspace=board.ws, identity=identity).exclude(state="void")
    ensure(
        not existing.filter(ended__isnull=True).exists()
        and not existing.filter(ended__gt=entered).exists()
        and not existing.filter(event=event).exists(),
        "同一设备尚未办结、已登记或占用时间重叠，请依次录入。",
    )
    cargo, amounts = manifest(event, call, d["purpose"], box)
    facts = dict(
        cargo=cargo,
        station=station.code,
        network=station.network,
        zone=station.zone,
        train=call.train.number if call else "",
        event=event.number,
        receipt=event.reference,
        station_time=event.at.isoformat(),
        device=box.code if box else wagon.serial,
        wagon=wagon.serial,
        scheme=wagon.scheme,
        operator=operator.name,
    )
    r = board.add(
        RailStay,
        "RST",
        author=board.req.member,
        wagon=wagon,
        call=call,
        station=station,
        entered=entered,
        identity=identity,
        facts=facts,
        basis="",
        **d,
    )
    chronology(r)
    r.basis = checksum(r)
    r.forecast = forecast(r)
    r.save(update_fields=["basis", "forecast"])
    for key, (weight, packages) in amounts.items():
        board.add(RailStayShare, stay=r, order_id=key, weight=weight, packages=packages)
    monitor(board, r)
    return r


def confirm(board, r, d):
    chronology(r, d["at"])
    ensure(r.basis == checksum(r), "请重新核实在站凭据。")
    evidence = board.add(RailStayRelease, "RSE", stay=r, author=board.req.member, **d)
    record_event(board.req, evidence, "return", reference=d["reference"], stay=r.number)
    revise(r, state="review")
    monitor(board, r)


def review(board, r, d):
    m = r.releases.get(state="draft")
    independent(board, m)
    ensure(board.req.member.pk != r.author_id, "请由未登记送达的主管核实。")
    accept = d["decision"] == "accept"
    if accept:
        chronology(r, m.at)
        ensure(r.basis == checksum(r), "请核对在站凭据。")
        for share in r.shares.select_related("order__shipment"):
            ensure_open(share.order.shipment)
    revise(
        m,
        state="active" if accept else "rejected",
        reviewer=board.req.member,
        decision=d["evidence"],
    )
    record_event(board.req, m, "review", state=m.state)
    revise(r, state="closed" if accept else "open", ended=m.at if accept else None)
    monitor(board, r)


def withdraw(board, r, d):
    ensure(not r.debits.filter(active=True).exists(), "在站记录已参与结算，请先核对账单。")
    ensure(not r.waivers.filter(state__in=("draft", "active")).exists(), "请先处理停计记录。")
    for share in r.shares.select_related("order__shipment"):
        ensure_open(share.order.shipment)
    for m in r.releases.filter(state__in=("draft", "active")):
        revise(m, state="void", reason=d["evidence"])
    revise(r, state="void", reason=d["evidence"])
    monitor(board, r)


def before_unload(hop, at):
    ensure(
        not RailStay.objects.filter(
            call=hop.last,
            purpose="unload",
            box__isnull=True,
            shares__order=hop.plan.order,
            placed__gt=at,
        )
        .exclude(state="void")
        .exists(),
        "卸车时间早于在站送达。",
    )


def movement(wagon, kind, at):
    if kind not in ("departure", "release", "couple"):
        return
    rows = wagon.stays.exclude(state="void").exclude(purpose="unload", box__isnull=False)
    if kind == "couple":
        rows = rows.filter(purpose="empty")
    ensure(
        not rows.filter(placed__gt=at).exists() and not rows.filter(ended__gt=at).exists(),
        "实际移动早于已登记的在站时间，请核对交还。",
    )

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Driver dispatch channel. Communication and position hints do not edit the run."""

from datetime import UTC, timedelta
from math import asin, ceil, cos, radians, sin, sqrt

from django.db.models import Count, Max, Q
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import Conflict, Scoped, positive_id, record_event, require, revise
from ..boards.base import resolve, route
from ..boards.duties import request_action, resolve_action
from ..boards.forms import choice, count, flag, instant, number, proof, validate
from ..boards.freight import ensure
from ..models import Role
from . import common as c
from . import dispatch as a
from .models import RoadDispatchNote, RoadSignal
from .plans import RUNS

LIVE = ("offered", "accepted", "active", "hold")
FRESH = timedelta(minutes=5)
FENCE = {"inside": "围栏内|Inside", "outside": "围栏外|Outside", "boundary": "位置待核对|Uncertain"}
FIX = [
    count("sequence", "站序", 1, 10000),
    choice("mode", "分享方式", {"once": "本次", "watch": "前台"}),
    flag("authorised", "同意分享"),
    instant("at", "测量时间"),
    number("lat", "纬度", "-90", "90", 6),
    number("lon", "经度", "-180", "180", 6),
    number("accuracy", "定位精度", "0", "100000", 1),
]
NOTE = [proof("消息", "body", 600), flag("priority", "优先")]
ACK = [count("message", "消息", 1, 2**63 - 1)]


def distance(p, lat, lon):
    a1, a2 = radians(float(p.lat)), radians(float(lat))
    dx = radians(float(p.lon) - float(lon))
    h = sin((a1 - a2) / 2) ** 2 + cos(a1) * cos(a2) * sin(dx / 2) ** 2
    return 12742000 * asin(sqrt(min(1, max(0, h))))


def estimate(stop, d, fence, m, accuracy):
    """Approximate remaining time by distance fraction only in the known corridor."""
    basis = dict(samples=stop.details.get("drive_samples", 0), drive=stop.drive)
    if stop.arrived:
        return None, "mismatch" if fence == "outside" else "onsite", basis
    if fence == "inside":
        return None, "candidate", basis
    if fence == "boundary" or not stop.road_id:
        return None, "uncertain", basis
    start = stop.road.origin
    length = distance(stop.place, start.lat, start.lon)
    travelled = distance(start, d["lat"], d["lon"])
    if length < max(500, accuracy * 5) or accuracy > 500:
        return None, "uncertain", basis
    if (
        m > length + max(accuracy, 0.1 * length)
        or travelled + m > max(length, float(stop.road.km) * 1000) * 1.15 + 2 * accuracy
    ):
        return None, "review", basis
    minutes = ceil(stop.drive * min(1, (m + accuracy) / length))
    at = d["at"].astimezone(UTC) + timedelta(minutes=minutes)
    latest = a.allowance(stop)[1] if stop.order_id else stop.run.shift.end
    late = at + (stop.end - stop.work) > latest
    return at, "late" if late else "estimate", dict(basis, remaining=minutes)


def position(board, r, d):
    require(board.req, (Role.DRIVER,))
    ensure(d["authorised"], "请确认仅为本运次分享定位。")
    ensure(r.state == "active" and r.shift.state == "active", "仅限当班运次。")
    stop = a.next_stop(r)
    if not stop or r.current != d["sequence"]:
        raise Conflict("当前站点已变化，请刷新。")
    now = timezone.now()
    at = d["at"].astimezone(UTC)
    ensure(
        max(r.last_at, now - timedelta(minutes=2)) <= at <= now + timedelta(seconds=5),
        "位置读数过期或时间错误。",
    )
    earlier = RoadSignal.objects.filter(stop=stop).first()
    if earlier:
        ensure(earlier.at < at, "已有更新的位置。")
    m = distance(stop.place, d["lat"], d["lon"])
    accuracy = max(1, ceil(d["accuracy"]))
    radius = stop.place.radius
    fence = (
        "inside" if m + accuracy <= radius else "outside" if m - accuracy > radius else "boundary"
    )
    eta, status, basis = estimate(stop, d, fence, m, accuracy)
    entered = earlier.entered if earlier else None
    details = dict(
        actor=board.req.member,
        at=at,
        mode=d["mode"],
        meters=round(m),
        radius=radius,
        accuracy=accuracy,
        fence=fence,
        eta=eta,
        status=status,
        basis=basis,
        entered=entered or (at if fence == "inside" else None),
    )
    if earlier:
        # Notify only on transitions, never retain a full trace.
        log = (
            earlier.fence != fence or earlier.actor != board.req.member or earlier.mode != d["mode"]
        )
        revise(earlier, **details)
        row = earlier
    else:
        row = board.add(RoadSignal, stop=stop, **details)
        log = True
    if log:
        record_event(
            board.req, row, "position", r.number, stop=stop.sequence, fence=fence, mode=d["mode"]
        )
    return row


def new_note(board, r, d):
    req = board.req
    crew = req.member.role == Role.DRIVER
    ensure(r.state in LIVE, "运次已结束。")
    ensure(r.shift.assigned_id or r.shift.relief_id, "未绑定司机账号，无法投递。")
    msg = board.add(RoadDispatchNote, run=r, author=req.member, from_crew=crew, **d)
    record_event(
        req, msg, "message", r.number, direction="crew" if crew else "desk", priority=msg.priority
    )
    if crew and msg.priority:
        request_action(
            req, route(RUNS, r.pk), "driver-priority", r.number + " · 请确认司机的优先消息"
        )
    return msg


def acknowledge(board, r, d):
    msg = r.messages.filter(pk=d["message"]).first()
    req = board.req
    ensure(
        msg
        and msg.author_id != req.member.pk
        and msg.from_crew != (req.member.role == Role.DRIVER),
        "仅限本次运次的收信方确认。",
    )
    if msg.seen:
        raise Conflict("对方已收到回执。")
    revise(msg, receipt=req.member, seen=timezone.now())
    record_event(req, msg, "acknowledged", r.number)
    if (
        msg.from_crew
        and msg.priority
        and not r.messages.filter(priority=True, from_crew=True, seen=None).exists()
    ):
        resolve_action(req, route(RUNS, r.pk), "driver-priority", "已回执")
    return msg


def message(row):
    return dict(
        id=row.pk,
        at=row.created_at,
        by=row.author.user.get_full_name() or row.author.user.username,
        crew=row.from_crew,
        priority=row.priority,
        body=row.body,
        seen=row.seen,
        byReader=(row.receipt.user.get_full_name() or row.receipt.user.username)
        if row.receipt_id
        else "",
    )


def latest(r, x):
    if not x:
        return
    p = getattr(x, "indication", None)
    if not p:
        return
    stale = (
        p.at < timezone.now() - FRESH
        or r.state != "active"
        or p.at < r.last_at
        or (bool(x.arrived) != (p.status in ("onsite", "mismatch")))
    )
    return dict(
        site=x.place.code,
        at=p.at,
        accuracy=p.accuracy,
        radius=p.radius,
        meters=p.meters,
        fence=p.fence,
        entered=p.entered,
        status=p.status,
        basis=p.basis,
        eta=None if stale else p.eta,
        stale=stale,
    )


def inbox(board):
    allowed = board.query().values("pk")
    unseen = RoadDispatchNote.objects.filter(
        workspace=board.ws,
        run_id__in=allowed,
        seen=None,
        from_crew=board.req.member.role != Role.DRIVER,
    )
    groups = (
        unseen.values("run_id", "run__number")
        .annotate(
            total=Count("pk"), priority=Count("pk", filter=Q(priority=True)), last=Max("created_at")
        )
        .order_by("-priority", "-last")
    )
    return dict(
        unread=unseen.count(),
        trips=[
            dict(
                id=x["run_id"],
                number=x["run__number"],
                count=x["total"],
                priority=x["priority"],
                at=x["last"],
            )
            for x in groups[:16]
        ],
    )


class FieldUpdates(Scoped, APIView):
    extension = "road"
    station_access = True
    write_roles = (*c.DISPATCH, Role.DRIVER)

    def get(self, request, pk=None):
        b = resolve(request, RUNS)
        if pk is None:
            return Response(inbox(b))
        r = b.obj(positive_id(pk))
        qs = r.messages.select_related("author__user", "receipt__user").order_by("-pk")
        if before := request.query_params.get("before"):
            qs = qs.filter(pk__lt=positive_id(before))
        rows = list(qs[:41])
        current = a.next_stop(r)
        return Response(
            dict(
                version=r.version,
                sequence=r.current,
                state=r.state,
                site=current.place.code if current else "",
                live=bool((r.shift.assigned_id or r.shift.relief_id) and r.state in LIVE),
                position=latest(r, current),
                messages=[message(x) for x in reversed(rows[:40])],
                more=len(rows) > 40,
            )
        )

    def post(self, request, pk=None):
        b = resolve(request, RUNS)
        r = b.obj(positive_id(pk))
        data = request.data.copy()
        kind = data.pop("kind", None)
        if kind == "position":
            item = position(b, r, validate(FIX, request, r, data))
        elif kind == "message":
            item = new_note(b, r, validate(NOTE, request, r, data))
        else:
            ensure(kind == "ack", "请指定有效的现场操作。")
            item = acknowledge(b, r, validate(ACK, request, r, data))
        return Response(dict(id=item.pk, version=item.version))

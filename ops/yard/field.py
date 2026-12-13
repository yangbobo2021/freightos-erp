# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Authorise physical entry and track the real position separately from each slot."""

from math import ceil

from django.db.models import Q
from django.utils import timezone

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..road import places
from . import bookings as b
from . import common as c
from . import demand as a
from .models import YardUse, YardVisit

PHASES = {**a.PHASES, "hold": "车辆待位|Staging"}
SCANNING = (*a.OPEN, "waiting")
WINDOW = "yard-access"
MOTION = "yard-stand"
SCALE = "yard-scale"


def warn(board, r, key, text):
    request_action(
        board.req,
        route(c.VISITS, r.pk),
        key,
        r.number + " · " + r.yard.code + " " + text,
        shipment=r.shipment,
    )


def resolve(board, r, key, text):
    resolve_action(board.req, route(c.VISITS, r.pk), key, text)


def phase(r):
    return b.schedule(r).filter(completed=None).first()


def current(r):
    return r.uses.filter(completed=None).select_related("point", "span").first()


def scales(x):
    return x and x.point.kind == "scale"


def minutes(lo, hi):
    return ceil((hi - lo) / a.MINUTE) if lo and hi else None


def stamp(board, r, kind, d, **details):
    t = d["at"]
    c.actual(t, r.last_at)
    ensure(not r.events.filter(reference=d["reference"], kind=kind).exists(), "该步骤凭证已使用。")
    e = b.event(board, r, kind, d, **details)
    r.last_at = t
    return e


def identify(board, r, d):
    t = d["at"]
    y = r.yard
    b.valid(r)
    ensure(
        r.start - y.early * a.MINUTE <= t <= r.start + y.late * a.MINUTE,
        "早到或迟到超出范围，请由调度改约。",
    )
    ensure(
        d["appointment"].strip() == r.reference
        and a.identity(d["driver"]) == r.driver_key
        and a.identity(d["plate"]) == r.plate_key
        and a.identity(d["trailer"]) == r.trailer_key
        and (not r.box or d["box"] == r.box),
        "请重新核对预约凭据、司机、车牌和箱号。",
    )
    ensure(not d["box"] or r.box, "需要登记实际箱号，请修正预约来源。")
    ensure(
        not a.rivals(r).filter(Q(state__in=a.INSIDE) | Q(departed__gt=t)).exists(),
        "车辆、司机或实箱已有未结束或较晚的进出记录。",
    )
    stamp(board, r, "arrive", d)
    revise(r, state="waiting", arrived=t, reason="")
    b.resolve(board, r, d["evidence"])


def refuse(board, r, d):
    ensure(not current(r), "已开始进闸，须先核对闸口实占。")
    stamp(board, r, "refused", d)
    v = r.plans.get(state="current")
    v.spans.update(held=False)
    revise(v, state="refused", reason=d["evidence"])
    revise(r, state="refused", reason=d["evidence"])
    b.resolve(board, r, d["evidence"])
    resolve(board, r, MOTION, d["evidence"])
    warn(board, r, WINDOW, "未放行，请与客户或调度核实处理")


def follow(board, r, d):
    ensure(d["at"] >= r.last_at, "不能早于拒绝入场记录。")
    stamp(board, r, "follow", d)
    revise(r, last_at=d["at"])
    resolve(board, r, WINDOW, d["evidence"])


def room(r, p, t, span):
    y = r.yard
    c.usable(y)
    hold = span is None
    delta = a.MINUTE if hold else span.end - span.start
    ensure(places.ranges(y.site, t, t + delta, delta // a.MINUTE), "场所未营业或预计窗口不足。")
    ensure(
        p and a.compatible(r, p, "hold" if hold else span.phase) and not c.blocked(p, t, t + delta),
        "请核实方向、箱货限制、在用状态和临时停用。",
    )
    ensure(
        not p.uses.filter(Q(completed=None) | Q(completed__gt=t)).exists(),
        "该位置尚未释放或存在较晚的实占记录。",
    )
    if not hold and p.pk != span.point_id:
        ensure(
            not p.spans.filter(held=True, start__lt=t + delta, end__gt=t)
            .exclude(plan__visit=r)
            .exists(),
            "替代位置已有预约。",
        )


def release(x, t, e):
    revise(x, completed=t, closed=e)


def start(board, r, d, hold=False):
    x = current(r)
    s = phase(r)
    t = d["at"]
    ensure(
        s is not None and s.began is None and (not x or (not x.span_id and not hold)),
        "请先结束当前占用。",
    )
    ensure(not hold or r.state == "inside", "待位仅限已入场车辆。")
    p = r.yard.points.filter(code=d["position"]).first()
    if not hold:
        ensure(
            p and (p.pk == s.point_id or not c.clerk(board.req)),
            "请按预约位置办理，调换需由仓管或主管处理。",
        )
    room(r, p, t, None if hold else s)
    if s.phase == "in":
        a.validate(r)
    e = stamp(
        board,
        r,
        "stage" if hold else "begin",
        d,
        phase="hold" if hold else s.phase,
        position=p.code,
        expected=s.point.code,
    )
    if x:
        release(x, t, e)
    if not hold:
        revise(s, began=t, held=p.pk == s.point_id)
    board.add(YardUse, visit=r, span=None if hold else s, point=p, began=t, opened=e)
    revise(r, last_at=t)
    if not hold:
        reconcile(board, r)


def finish(board, r, d):
    t = d["at"]
    x = current(r)
    ensure(x and t > x.began and d["position"] == x.point.code, "实际位置不符，或未到结束时间。")
    s = x.span
    if scales(x):
        slip = x.tickets.order_by("-pk").first()
        ensure(slip and slip.state in ("clear", "accepted"), "请先办理过磅并处理差异。")
    key = s.phase if s else "hold"
    e = stamp(board, r, "finish", d, phase=key, position=x.point.code)
    release(x, t, e)
    if s:
        revise(s, completed=t, held=False)
    if key == "in":
        r.entered = t
        r.state = "inside"
    elif key == "service":
        r.measured = minutes(x.began, t)
    elif key == "out":
        v = r.plans.get(state="current")
        ensure(not v.spans.filter(completed=None).exists(), "仍有未完成步骤。")
        revise(v, state="done", reason=d["evidence"])
        r.state = "done"
        r.departed = t
        resolve(board, r, MOTION, d["evidence"])
        if r.order_id:
            record_event(
                board.req, r.order, "yard_completed", visit=r.number, reference=d["reference"]
            )
    revise(r, last_at=t)
    if r.state in a.INSIDE:
        reconcile(board, r)


def reconcile(board, r):
    x = current(r)
    y = r.yard
    t = timezone.now()
    down = y.state != "active" or y.site.state != "active"
    active = x and c.blocked(x.point, t, t + a.MINUTE)
    pending = any(c.blocked(s.point, s.start, s.end) for s in b.schedule(r).filter(began=None))
    if down or active or pending:
        warn(board, r, MOTION, "现场位置受影响，请与场站核对实占或调换")
    else:
        resolve(board, r, MOTION, "现场资源重新可用")


def impacted(board, yard):
    visits = YardVisit.objects.filter(yard=yard, state__in=a.INSIDE).select_related(*a.JOINS)
    for r in visits:
        reconcile(board, r)

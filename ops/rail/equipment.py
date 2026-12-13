# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Commercial admission and custody. No inference of infrastructure or vehicle clearance."""

import re
from datetime import timedelta

from django.utils import timezone

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..controls.registers import independent
from ..movement import CONTAINERS
from . import common as c
from .models import RailStation, RailWagon, WagonEvent, WagonRenewal


def normalized(scheme, authority, number):
    if scheme == "local":
        ensure(authority, "当地编号需指定登记机构或路网。")
        return number, "local:" + str(len(authority)) + ":" + authority + number
    serial = re.sub(r"[\s\-–—]", "", number)
    if scheme == "evn":
        ensure(re.fullmatch(r"[0-9]{12}", serial) and int(serial), "欧洲车辆号应为 12 位数字。")
        parts = [int(x) * (2 if i % 2 == 0 else 1) for i, x in enumerate(serial)]
        ensure(sum(n // 10 + n % 10 for n in parts) % 10 == 0, "欧洲车辆号校验位不符。")
    else:
        match = re.fullmatch(r"([A-Z]{2,4})([0-9]{1,6})", serial)
        ensure(match, "请填写 2 至 4 位报告标记及 1 至 6 位数字车号。")
        return serial, "mark:" + match[1] + str(int(match[2]))
    return serial, scheme + ":" + serial


def add_station(board, d):
    for key, sub in [("gauges", "gauge"), ("categories", "category"), ("services", "service")]:
        d[key] = c.picked(d[key], sub)
    ensure(("siding" not in d["services"]) or d["yard"], "请补充专用线名称。")
    return board.add(RailStation, "RST", author=board.req.member, **d)


def review(board, r, d):
    independent(board, r)
    ok = d["decision"] == "accept"
    if ok:
        if isinstance(r, RailStation):
            ensure(r.operator.active, "场站运营企业已停用。")
        else:
            ensure(r.owner.active, "所有权人已停用。")
            ensure(min(r.end, r.inspection) >= timezone.localdate(), "授权或复核已过期。")
    revise(
        r, state="active" if ok else "rejected", reviewer=board.req.member, decision=d["evidence"]
    )
    if ok and isinstance(r, RailWagon):
        alert(board, r)


def alert(board, w):
    target = route(c.WAGONS, w.pk)
    resolve_action(board.req, target, "wagon-due", "期限重新核对")
    if w.state == "active":
        due = min(w.end, w.inspection) - timedelta(days=7)
        request_action(
            board.req,
            target,
            "wagon-due",
            w.serial + " · 核对车皮使用期限与检验",
            due=due,
            urgent=due <= timezone.localdate(),
        )


def layouts(items):
    patterns = []
    for row in items:
        values = sorted(s.strip() for s in row["pattern"].split("+"))
        ensure(
            1 <= len(values) <= 10 and set(values) <= set(CONTAINERS),
            "请按系统箱型登记已批准组合，例如 20GP+20GP。",
        )
        ensure(values not in patterns, "同一箱型组合请只登记一次。")
        patterns.append(values)
    return patterns


def add_wagon(board, d):
    d["serial"], d["identity"] = normalized(d["scheme"], d["authority"], d["serial"])
    ensure(d["start"] <= min(d["end"], d["inspection"]), "授权期或检验期有误。")
    d["patterns"] = layouts(d["patterns"])
    if d["patterns"]:
        ensure(d["kind"] in ("flat", "well", "special"), "所选车种不办理箱位。")
    ensure(d["patterns"] or d["kind"] != "well", "请登记核准箱位。")
    ensure(not d["shared"] or d["kind"] != "tank", "罐车须整车。")
    d["categories"] = c.picked(d["categories"], "category")
    return board.add(RailWagon, "WGN", author=board.req.member, **d)


def original(w):
    return {"reference": w.reference, "end": str(w.end), "inspection": str(w.inspection)}


def renew(board, w, d):
    ensure(
        w.end <= d["end"]
        and w.inspection <= d["inspection"]
        and (w.end, w.inspection) != (d["end"], d["inspection"]),
        "续期不得缩短既有有效期，至少延长一项。",
    )
    ensure(min(d["end"], d["inspection"]) >= timezone.localdate(), "续期后使用权和检验必须有效。")
    r = board.add(WagonRenewal, "WGR", wagon=w, author=board.req.member, original=original(w), **d)
    request_action(
        board.req, route(c.RIGHTS, r.pk), "wagon-review", r.number + " · 核实车皮续期", urgent=False
    )
    return c.RIGHTS, r


def approval(board, r, d):
    independent(board, r)
    ok = d["decision"] == "accept"
    if ok:
        w = r.wagon
        ensure(
            w.state == "active" and w.owner.active and original(w) == r.original, "车皮资料已变。"
        )
        ensure(min(r.end, r.inspection) >= timezone.localdate(), "申请已过期。")
        revise(w, reference=r.reference, end=r.end, inspection=r.inspection)
        record_event(
            board.req, w, "extend", document=r.number, original=r.original, new=original(w)
        )
        alert(board, w)
    revise(
        r, reviewer=board.req.member, decision=d["evidence"], state="active" if ok else "rejected"
    )
    resolve_action(board.req, route(c.RIGHTS, r.pk), "wagon-review", r.decision)


def ready(w, start, end):
    ensure(
        w.state == "active" and not w.held and w.owner.active, f"{w.serial} · 车皮未启用或已停用。"
    )
    ensure(
        w.start <= start and end <= min(w.end, w.inspection),
        f"{w.serial} · 使用权或检验无法覆盖全程。",
    )


def record(board, w, kind, d, target, **details):
    from . import stays

    c.chronological(d["at"], w.last_at)
    stays.movement(w, kind, d["at"])
    event = board.add(
        WagonEvent,
        "WE",
        wagon=w,
        kind=kind,
        origin=w.station,
        station=target,
        actor=board.req.member,
        details=details,
        **d,
    )
    record_event(
        board.req,
        event,
        kind,
        w.serial,
        reference=d["reference"],
        station=target.number if target else None,
    )
    return event


def custody(board, w, kind, d):
    from . import timetable as t

    active = w.slots.filter(state__in=t.RESERVED)
    if kind in ("release", "receive"):
        ensure(not active.exists(), "车皮已有在用班列。")
    if kind == "handover" and active.exists():
        ensure(
            not active.filter(state__in=("coupled", "isolated", "missed")).exists()
            and active.order_by("first__start").first().first.start >= d["at"],
            "交接时间与现有班列冲突。",
        )
    target = (
        d.pop("station", None) if kind == "receive" else None if kind == "release" else w.station
    )
    if kind in ("receive", "handover"):
        c.valid_station(target, w.gauge, ["empty"])
        on = c.local(target, d["at"]).date()
        ready(w, on, on)
    if kind == "resume":
        ensure(
            w.events.filter(kind="hold").latest("pk").actor_id != board.req.member.pk,
            "请由未发起停用的主管确认恢复。",
        )
    record(board, w, kind, d, target)
    changes = dict(last_at=d["at"])
    if kind in ("resume", "hold"):
        changes["held"] = kind == "hold"
        if kind == "hold":
            request_action(
                board.req, route(c.WAGONS, w.pk), "wagon-hold", w.serial + " · 核实停用及受影响班列"
            )
        else:
            resolve_action(board.req, route(c.WAGONS, w.pk), "wagon-hold", d["evidence"])
    else:
        changes.update(station=target, holder=d["counterparty"] if target else "")
    revise(w, **changes)
    if kind in ("hold", "resume"):
        for slot in active.select_related("train"):
            t.held_task(board, slot.train)

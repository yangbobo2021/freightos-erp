# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Elapsed-time guardrails from an approved operator policy, never legal defaults."""

from dataclasses import dataclass
from datetime import timedelta
from math import ceil

from django.db.models import Q

from ..boards.freight import ensure
from .availability import Checks, compatible, require_all
from .models import OutsideDuty, RoadShift

RULES = "shift-rules"
EXTERNAL = "outside-hours"
SHIFTS = "driver-duties"
BOOKED = ("pending", "ready", "active")
OPEN = ("pending", "ready")
STATES = {
    "pending": "待确认|Offered",
    "ready": "待出车|Ready",
    "active": "在岗|On duty",
    "ended": "已收车|Ended",
    "void": "已取消|Cancelled",
    "declined": "已退回|Declined",
}
PERSON = {"driver": "主驾|Lead", "partner": "搭班|Relief"}
ACTIVITY = {"work": "其他在岗|Other work", "drive": "行驶|Driving", "rest": "休息|Break"}
EVENTS = {
    "alert": "班次预警|Duty warning",
    "accept": "确认班次|Accepted",
    "decline": "退回|Declined",
    "begin": "出车检查|Started",
    "defect": "设备问题|Defect",
    "void": "取消|Cancelled",
    "finish": "收车|Ended",
    "review": "异常复核|Reviewed",
    **ACTIVITY,
}
MAX_DAYS = 28


def minutes(delta):
    return ceil(delta.total_seconds() / 60)


@dataclass
class Block:
    start: object
    end: object
    drive: int
    rule: object = None
    number: str = ""


def crowded(rows, start, end):
    return rows.filter(
        Q(start__lt=end, end__gt=start, state__in=BOOKED)
        | Q(began__lt=end, end__gt=start, state="active")
        | Q(began__lt=end, ended__gt=start, state="ended")
    )


def used(resource):
    return Q(power=resource) | Q(trailer=resource)


def working(driver):
    return Q(driver=driver) | Q(partner=driver)


def hours(rows, start, end):
    duty = driving = 0
    for b in rows:
        n = minutes(min(b.end, end) - max(b.start, start))
        if n > 0:
            duty += n
            driving += min(n, b.drive)
    return duty, driving


def block(r, driver):
    if r.state == "ended":
        return Block(
            r.began, r.ended, r.driven if driver == r.driver_id else r.shared, r.rule, r.number
        )
    return Block(min(r.start, r.began) if r.began else r.start, r.end, r.drive, r.rule, r.number)


def crew_hours(r, driver, start, *, starting=False):
    rule = r.rule
    span = timedelta(days=MAX_DAYS + 2)
    left = start - span
    right = r.end + span
    q = RoadShift.objects.filter(working(driver)).exclude(pk=r.pk)
    if starting:
        ensure(not q.filter(state="active").exists(), driver.code + " · 还有班次未收车。")
    ensure(not q.filter(flagged=True, state="ended").exists(), driver.code + " · 既往异常待核实。")
    existing = crowded(q, left, right).select_related("rule")
    entries = [block(x, driver.pk) for x in existing]
    entries.extend(
        Block(x.start, x.end, x.drive, None, x.number)
        for x in OutsideDuty.objects.filter(
            driver=driver, start__lt=right, end__gt=left, state="active"
        )
    )
    for b in entries:
        gap = max(b.start - r.end, start - b.end)
        ensure(
            gap >= timedelta(minutes=max(rule.rest, b.rule.rest if b.rule else 0)),
            f"{driver.code} · 与 {b.number} 重叠或班间休息不足。",
        )
    new = Block(start, r.end, r.drive, rule, r.number)
    entries.append(new)
    planned = {}
    # Inserting a shift earlier can invalidate an already reserved later window.
    for b in entries:
        if not b.rule or b.end < start:
            continue
        since = b.end - timedelta(days=b.rule.days)
        if since >= r.end:
            continue
        duty, drive = hours(entries, since, b.end)
        ensure(
            duty <= b.rule.window_span and drive <= b.rule.window_drive,
            f"{driver.code} · 超出滚动工时或驾驶限额。",
        )
        if b is new:
            planned = dict(
                duty=duty,
                driving=drive,
                days=b.rule.days,
                sources=[
                    x.number for x in entries if x is not b and x.end > since and x.end <= b.start
                ],
            )
    return planned


def check_assets(r, start, *, starting=False):
    frames = RoadShift.objects.exclude(pk=r.pk)
    remaining = {}
    for asset in r.units:
        others = frames.filter(used(asset))
        ensure(not crowded(others, start, r.end).exists(), asset.code + " · 设备时段已占用。")
        if starting:
            ensure(not others.filter(state="active").exists(), asset.code + " · 还有班次未收车。")
        kms = asset.km + r.km
        if asset.service_km is not None:
            for x in others.filter(state__in=BOOKED).order_by("start"):
                kms += x.km
            ensure(kms < asset.service_km, asset.code + " · 全部已排班次将触及保养里程。")
            remaining[asset.code] = str(asset.service_km - kms)
    return remaining


def verify(r, *, starting=None):
    rule = r.rule
    when = starting or r.start
    ensure(when < r.end, "已超过计划结束时刻，请重新排班。")
    start = min(when, r.start)
    ensure(r.end - start <= timedelta(minutes=rule.span), "班次总时长超过上限。")
    ensure(r.drive <= rule.drive, "计划驾驶超过单班上限。")
    required = r.drive + ((r.drive - 1) // rule.continuous) * rule.pause
    ensure(timedelta(minutes=required) <= r.end - when, "预留时段不足以容纳驾驶和规定休息。")
    ensure(
        rule.fleet_id == r.fleet.pk
        and rule.state == "active"
        and set(r.countries) <= set(rule.countries),
        "请核对工时规则与地域。",
    )
    ensure(r.driver_id != r.partner_id, "不得安排同一人搭班。")
    ensure(compatible(r.power, r.trailer), "请核对动力车辆与挂具组合。")
    engine = Checks(r.workspace, start, r.end, [r.fleet.pk])
    first, last = engine.dates(r.fleet)
    ensure(rule.start <= first and rule.end >= last, "工时规则未覆盖完整班次。")
    assets = check_assets(r, start, starting=starting is not None)
    crew = {x.code: crew_hours(r, x, start, starting=starting is not None) for x in r.crew}
    results = []
    from ..models import Role

    for driver in r.crew:
        ensure(
            not driver.account_id or (driver.account.active and driver.account.role == Role.DRIVER),
            "绑定司机账号已停用或岗位已变更。",
        )
    for x in [r.fleet, *r.units, *r.crew]:
        if x != r.fleet:
            ensure(x.fleet_id == r.fleet.pk, "请选用同一车队的人员与设备。")
        results.extend(
            engine.check(
                x, countries=r.countries, categories=r.categories, power=r.power.kind, km=r.km
            )
        )
    require_all(results)
    return dict(
        rule=rule.number,
        crew=crew,
        capacity=assets,
        documents=sorted({num for x in results for num in x.evidence}),
    )


def elapsed(r, at, *, segments=False):
    log = r.events.filter(kind__in=("begin", "work", "drive", "rest", "finish")).order_by(
        "at", "pk"
    )
    total = {"driver": 0, "partner": 0}
    segment = total.copy()
    peak = total.copy()
    paused = 0
    last = None
    for event in [*log, None]:
        end = min(at, event.at) if event else at
        if last:
            seconds = max(0, (end - last.at).total_seconds())
            if last.kind == "drive":
                k = last.person
                total[k] += seconds
                segment[k] += seconds
                peak[k] = max(peak[k], segment[k])
            elif last.kind == "rest":
                paused += seconds
                if seconds >= 60 * r.rule.pause:
                    segment = dict.fromkeys(segment, 0)
        if event and event.at >= at:
            break
        last = event
    if segments:
        return {k: ceil(v / 60) for k, v in segment.items()}
    return dict(
        driven=ceil(total["driver"] / 60),
        shared=ceil(total["partner"] / 60),
        peak=ceil(max(peak.values()) / 60),
        paused=int(paused // 60),
        span=minutes(at - r.began) if r.began else 0,
    )


def limits(r, at, values):
    issues = []
    if at > r.end:
        issues.append("late")
    if values["span"] > r.rule.span:
        issues.append("span")
    if max(values["driven"], values["shared"]) > r.rule.drive:
        issues.append("driving")
    if values["peak"] > r.rule.continuous:
        issues.append("continuous")
    if values["driven"] + values["shared"] > r.drive:
        issues.append("plan")
    return issues

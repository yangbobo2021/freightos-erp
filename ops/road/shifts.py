# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import amount_text as num
from ..boards.freight import ensure
from ..dossiers.common import chronological
from ..models import Role
from . import common as c
from . import maintenance as shop
from . import roster as s
from .models import DutyEvent, RoadShift

ISSUES = {
    "movement": "里程与驾驶记录不一致|Distance and driving time disagree",
    "late": "实际超班|Late finish",
    "driving": "驾驶总时长超限|Driving limit exceeded",
    "span": "在岗时长超限|Duty limit exceeded",
    "continuous": "连续驾驶超限|Long driving stretch",
    "plan": "超过计划驾驶时间|Excess planned driving",
    "km": "超过计划里程|Distance above plan",
    "maintenance": "检修或保养限制|Service required",
    "licence": "资质发生变化|Credential changed",
    "policy": "排班规则发生变化|Policy changed",
    "outside": "外部工时影响|Outside work conflict",
    "resource": "人员或设备暂停|Resource suspended",
    "hours": "工时或休息冲突|Hours conflict",
}


def operational(r):
    return r.state == "active" and not r.flagged


def alerts(r):
    return sorted({k for x in r.events.all() for k in x.details.get("issues", [])})


def task(board, r):
    key = route(s.SHIFTS, r.pk)
    resolve_action(board.req, key, "fleet-duty", r.state)
    if r.state in ("void", "declined"):
        return
    issue = r.flagged
    task = (
        "处理车班异常"
        if issue
        else {"pending": "核实司机接班", "ready": "跟进出车检查", "active": "核实收车记录"}.get(
            r.state
        )
    )
    if task:
        request_action(
            board.req,
            key,
            "fleet-duty",
            r.number + " · " + task,
            due=timezone.localdate()
            if issue
            else c.local(r.fleet, r.end if r.state == "active" else r.start),
            urgent=issue,
        )


def log(board, r, kind, at, evidence, person="", **details):
    board.add(
        DutyEvent,
        shift=r,
        kind=kind,
        actor=board.req.member,
        at=at,
        evidence=evidence,
        person=person,
        details=details,
    )


def flag(board, r, issues):
    if not issues:
        return
    revise(r, flagged=True, review="", reviewer=None)
    log(
        board,
        r,
        "alert",
        timezone.now(),
        " · ".join(ISSUES[k].split("|")[0] for k in issues),
        issues=issues,
    )
    task(board, r)


def warn(board, q, issue):
    for x in (
        q.filter(state__in=s.BOOKED)
        .select_related("fleet", "driver", "partner", "power", "trailer", "rule")
        .distinct()
    ):
        try:
            s.verify(x)
        except ValidationError:
            flag(board, x, [issue])


def asset_change(board, x):
    warn(board, RoadShift.objects.filter(s.used(x)), "maintenance")


def resource_change(board, x):
    from .models import RoadAsset, RoadDriver

    q = RoadShift.objects.all()
    if isinstance(x, RoadAsset):
        q = q.filter(s.used(x))
    elif isinstance(x, RoadDriver):
        q = q.filter(s.working(x))
    else:
        q = q.filter(fleet=x)
    warn(board, q, "resource")


def offered(board, r, d):
    rule = d["rule"]
    start, end = d["start"], d["end"]
    ensure(start < end and timezone.now() < end, "请核对尚未结束的排班时段。")
    d.update(
        countries=c.unique(d["countries"], "country"),
        categories=c.unique(d["categories"], "category"),
    )
    r = RoadShift(fleet=rule.fleet, workspace=board.ws, author=board.req.member, **d)
    snapshot = s.verify(r)
    r = board.add(
        RoadShift,
        "SHIFT",
        fleet=rule.fleet,
        assigned_id=r.driver.account_id,
        relief_id=r.partner.account_id if r.partner else None,
        author=board.req.member,
        snapshot=snapshot,
        **d,
    )
    task(board, r)
    return r


def team(r):
    return [key for key in s.PERSON if getattr(r, key + "_id")]


def role(board, r, person):
    ensure(person in team(r), "此班次没有该司机。")
    driver = getattr(r, person)
    m = board.req.member
    if driver.account_id:
        ensure(m.pk == driver.account_id and m.role == Role.DRIVER, "请由绑定司机本人操作。")
    else:
        ensure(m.role in c.DISPATCH, "请由调度登记未绑定司机的凭据。")
    return driver


def accepted(r):
    return {x.person for x in r.events.all() if x.kind == "accept"}


def decide(board, r, d):
    key, at = d["person"], d["at"]
    role(board, r, key)
    already = accepted(r)
    ensure(key not in already, "本司机已确认。")
    chronological(at)
    ensure(at < r.end, "班次已结束。")
    ok = d["decision"] == "accept"
    if ok:
        ensure(not r.flagged, "该班次已出现异常，请调度核实。")
    log(board, r, d["decision"], at, d["evidence"], key)
    if ok:
        state = "ready" if len(already) + 1 == len(team(r)) else "pending"
        revise(r, state=state, last_at=max(at, r.last_at) if r.last_at else at)
    else:
        from .plans import unassign

        unassign(board, r, d["evidence"])
        revise(r, state="declined", reason=d["evidence"], last_at=at, flagged=False)
    task(board, r)


def check_activity(board, r):
    member = board.req.member
    if member.role == Role.DRIVER:
        ensure(member.pk in (x.account_id for x in r.crew), "请由本班司机操作。")
    else:
        ensure(
            member.role in c.DISPATCH
            and not any(
                x.account_id and x.account.active and x.account.role == Role.DRIVER for x in r.crew
            ),
            "已绑定的司机须在本人终端登记。",
        )


def start(board, r, d):
    check_activity(board, r)
    at = d["at"]
    chronological(at, r.last_at)
    ensure(not r.flagged, "请先复核异常。")
    checks = d["checks"]
    required = {(x.registration, item) for x in r.units for item in r.rule.checks}
    ensure(
        len(checks) == len(required)
        and {(x["registration"], x["item"]) for x in checks if x["passed"]} == required,
        "请逐车核对检查清单，异常请走故障停用。",
    )
    ensure(
        d["power"] == r.power.registration
        and d["trailer"] == (r.trailer.registration if r.trailer else ""),
        "实际车辆或挂具不符。",
    )
    shop.reading(board, r.power, at, d["km"], d["evidence"], "start", r.number)
    snapshot = s.verify(r, starting=at)
    log(
        board, r, "begin", at, d["evidence"], checks=checks, opening=num(d["km"]), snapshot=snapshot
    )
    revise(r, began=at, opening=d["km"], state="active", activity="work", last_at=at)
    task(board, r)


def defect(board, r, d):
    m = board.req.member
    if m.role == Role.DRIVER:
        ensure(any(x.account_id == m.pk for x in r.crew), "请由所属司机记录。")
    which = d.pop("asset")
    asset = getattr(r, which)
    ensure(asset, "请核对车辆和挂具。")
    chronological(d["at"], r.last_at)
    job = shop.defect(board, asset, **d)
    log(board, r, "defect", d["at"], d["evidence"], service=job.number)
    r.refresh_from_db()
    if not r.flagged:
        flag(board, r, ["maintenance"])


def update(board, r, d):
    kind = d["activity"]
    person = d["person"]
    if kind == "drive":
        role(board, r, person)
        ensure(
            not r.runs.filter(
                state__in=("active", "hold"), stops__state__in=("arrived", "handling", "handled")
            ).exists(),
            "请先完成本站交接并确认离场。",
        )
        ensure(
            not r.flagged and not r.runs.filter(state="hold").exists(),
            "异常待核实，请暂缓开始新的驾驶时段。",
        )
    else:
        check_activity(board, r)
        ensure(not person, "仅驾驶时段填写驾驶人。")
    at = d["at"]
    chronological(at, r.last_at)
    ensure((kind, person) != (r.activity, r.person), "作业状态未变化。")
    before = s.elapsed(r, at)
    issues = s.limits(r, at, before)
    log(board, r, kind, at, d["evidence"], person, elapsed=before)
    revise(
        r,
        activity=kind,
        person=person,
        last_at=at,
        driven=before["driven"],
        shared=before["shared"],
    )
    flag(board, r, issues)


def finish(board, r, d):
    from .routing import END_STATES

    check_activity(board, r)
    ensure(not r.runs.exclude(state__in=END_STATES).exists(), "请先完成或撤回未结运次。")
    ensure(not r.runs.filter(ended__gt=d["at"]).exists(), "收车早于运次结束。")
    ensure(not r.runs.filter(closing__gt=d["km"]).exists(), "收车里程小于运次已报里程。")
    at, km = d["at"], d["km"]
    chronological(at, r.last_at)
    ensure(at > r.began, "结束时间须晚于出车时间。")
    shop.reading(board, r.power, at, km, d["evidence"], "finish", r.number, d["fuel"], d["energy"])
    actual = km - r.opening
    if r.trailer_id:
        shop.reading(board, r.trailer, at, r.trailer.km + actual, d["evidence"], "towed", r.number)
    details = s.elapsed(r, at)
    issues = s.limits(r, at, details)
    if actual > r.km:
        issues.append("km")
    if bool(actual) != bool(details["driven"] + details["shared"]):
        issues.append("movement")
    if any(x.service_km is not None and x.km >= x.service_km for x in r.units):
        issues.append("maintenance")
    log(
        board,
        r,
        "finish",
        at,
        d["evidence"],
        elapsed=details,
        closing=num(km),
        distance=num(actual),
    )
    revise(
        r,
        state="ended",
        ended=at,
        last_at=at,
        closing=km,
        activity="",
        person="",
        driven=details["driven"],
        shared=details["shared"],
    )
    if issues:
        flag(board, r, issues)
    else:
        task(board, r)
    q = RoadShift.objects.filter(
        Q(driver__in=r.crew) | Q(partner__in=r.crew) | Q(power__in=r.units) | Q(trailer__in=r.units)
    )
    warn(board, q, "hours")


def review(board, r, d):
    actor = board.req.member
    ensure(
        actor.pk != r.author_id
        and not r.events.exclude(kind__in=["alert", "review"]).filter(actor=actor).exists(),
        "请由未排班且未参与本班作业的主管核实。",
    )
    if r.state in s.BOOKED:
        s.verify(r)
    log(board, r, "review", timezone.now(), d["evidence"])
    revise(r, flagged=False, review=d["evidence"], reviewer=actor)
    task(board, r)


def cancel(board, r, d):
    from .plans import unassign

    unassign(board, r, d["evidence"])
    log(board, r, "void", timezone.now(), d["evidence"])
    revise(r, state="void", flagged=False, reason=d["evidence"])
    task(board, r)

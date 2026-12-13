# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Contract applicability, off-clock evidence and historical exposure estimates."""

import re
from datetime import datetime
from decimal import Decimal

from django.utils import timezone

from ..access import revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import amount_text, canonical_digest, ensure
from ..controls.registers import independent
from ..money import formatted, require_amount
from . import common as c
from . import railclock as clock
from .models import RailTariff, RailWaiver

RATES = "rail-tariffs"
WAIVERS = "rail-waivers"
DIRECTION = {"AR": "应收|Receivable", "AP": "应付|Payable"}
METHODS = {"elapsed": "累计实际时长|Elapsed", "local": "本站切日|Station day"}
EQUIPMENT = {"wagon": "车皮|Wagon", "box": "货箱|Container"}
SERVICES = {
    "demurrage": "车皮滞期|Car demurrage",
    "storage": "站内堆存|Storage",
    "hire": "设备租用|Equipment hire",
    "holding": "留置服务|Holding",
}
TRIGGERS = {
    "placed": "实际送达|Actual placement",
    "constructive": "待送|Constructive placement",
    "notified": "通知|Notification",
}
FIRST = {
    "current": "含首个不完整日|Include first partial day",
    "next": "从首个完整日起|First full day",
}
ROUNDING = {"start": "末期按开始计|Started period", "full": "末期按结束计|Complete period only"}
DAYS = {"calendar": "自然日|Calendar", "working": "作业日|Working"}
SHARES = {
    "gross": "含箱毛重|Gross kg",
    "packages": "件数|Packages",
    "even": "委托均分|Equal per booking",
}
CAUSES = {
    "carrier": "承运延误|Carrier delay",
    "station": "站点关闭|Station closed",
    "admin": "手续暂缓|Formalities",
    "other": "协议另免|Agreed exclusion",
}
EXTRAS = {
    "switch": "调车|Switching",
    "weigh": "过磅|Weighing",
    "redirect": "改运|Diversion",
    "empty": "空车退回|Empty release",
    "transfer": "换装|Transfer",
    "instructions": "指令处理|Instructions",
    "other": "另约服务|Other",
}
STATES = {
    "draft": "待复核|In review",
    "active": "生效|Active",
    "rejected": "退回|Rejected",
    "retired": "已停用|Retired",
}
KEYS = ("station_id", "operator_id", "party_id", "direction", "service", "purpose", "equipment")
PENDING = ("active", "draft")


def normalize(d, terms):
    ensure(d["start"] <= d["end"], "请核对合同日期。")
    ensure(d["purpose"] != "empty" or d["equipment"] == "wagon", "空车留置仅按车。")
    ensure(d["service"] != "demurrage" or d["equipment"] == "wagon", "车皮滞期仅按车。")
    ensure(not terms["pause"] or d["trigger"] != "placed", "实际送达起计无需调入暂停。")
    if d["method"] == "local":
        ensure(
            not terms["step"] and re.fullmatch("([01][0-9]|2[0-3]):[0-5][0-9]", terms["cut"]),
            "本站切日使用 24 小时时刻，不填累计步长。",
        )
        working = "working" in (terms["free_days"], terms["charge_days"])
        ensure(bool(d["calendar"]) == working, "按作业日请指定日历，自然日无需指定。")
        if working:
            cal = d["calendar"]
            ensure(
                cal.country == d["station"].place[:2] and cal.zone == d["station"].zone,
                "请使用本站所在地区及时区的作业日历。",
            )
    else:
        ensure(
            terms["step"]
            and not d["calendar"]
            and terms["first"] == "current"
            and terms["cut"] == "00:00"
            and terms["free_days"] == terms["charge_days"] == "calendar",
            "累计时长只需填写计量步长，请保留切日默认值。",
        )
    currency = d["currency"]
    for key in ("floor", "cap"):
        if terms[key] is not None:
            value = require_amount(terms[key], currency, positive=False)
            terms[key] = formatted(value, currency)
    ensure(
        not terms["cap"] or Decimal(terms["cap"]) >= Decimal(terms["floor"]), "计费上限低于保底。"
    )
    last = 0
    for step in d["tiers"]:
        until = step["through"]
        ensure(
            last is not None and (until is None or until > last),
            "请按升序提供每档最后一个计费单位。",
        )
        last = until
        step["rate"] = amount_text(step["rate"])
    ensure(last is None, "最后一档截止请留空。")
    c.picked(d["charges"], "code")
    for x in d["charges"]:
        x["rate"] = amount_text(x["rate"])


def validate(t):
    c.valid_station(t.station)
    ensure(t.operator.active and t.party.active, "请核实往来方和办理企业。")
    match = {k: getattr(t, k) for k in KEYS}
    ensure(
        not RailTariff.objects.filter(
            workspace_id=t.workspace_id,
            state__in=PENDING,
            start__lte=t.end,
            end__gte=t.start,
            **match,
        )
        .exclude(pk=t.pk)
        .exists(),
        "此范围已有有效或待核准的计费合同。",
    )


def create(board, d, keys):
    terms = {k: d.pop(k) for k in keys}
    normalize(d, terms)
    t = board.add(RailTariff, "RTP", author=board.req.member, terms=terms, **d)
    validate(t)
    request_action(board.req, route(RATES, t.pk), "rail-price", t.number + " · 核对铁路计费约定")
    return t


def review(board, t, d):
    independent(board, t)
    ok = d["decision"] == "accept"
    if ok:
        validate(t)
    revise(
        t, state="active" if ok else "rejected", reviewer=board.req.member, decision=d["evidence"]
    )
    resolve_action(board.req, route(RATES, t.pk), "rail-price", t.state)


def retire(board, t, d):
    ensure(not t.bills.filter(state__in=("draft", "approved")).exists(), "请先处理在办结算。")
    ensure(not t.waivers.filter(state="draft").exists(), "请先处理待核停计。")
    revise(t, state="retired", reason=d["evidence"])


def applies(t, r):
    ensure(t.state == "active" and r.state != "void", "请选择有效合同和未撤销的在站记录。")
    ensure(
        t.station_id == r.station_id
        and t.purpose == r.purpose
        and t.operator_id == r.operator_id
        and (t.equipment == "box") == bool(r.box_id),
        "本站、办理企业、作业或设备不属于此合同。",
    )
    service = c.local(r.station, r.placed).date()
    ensure(t.start <= service <= t.end, "合同未覆盖本站实际送达日。")
    ensure(t.operator.active and t.party.active, "请核实办理企业和往来主体。")
    ensure(getattr(r, t.trigger), "合同起算时刻未登记。")


def preview(t, r, until=None):
    applies(t, r)
    now = timezone.now()
    end = r.ended or until or now
    ensure(
        end <= now and (not r.ended or until in (None, r.ended)),
        "已核记录按实际交还时刻试算，在站估算不能晚于当前时间。",
    )
    data = clock.assess(t, r, end)
    data.update(clock.cost(t, data["debits"]))
    if not r.ended and (watch := r.forecast.get("watch")):
        due = datetime.fromisoformat(watch)
        if due > end:
            prediction = clock.assess(t, r, due)
            data["prediction"] = dict(
                at=watch,
                count=r.forecast["count"],
                total=clock.cost(t, prediction["debits"])["total"],
            )
    return data


def freeze(t):
    return dict(
        number=t.number,
        station=t.station.code,
        network=t.station.network,
        zone=t.station.zone,
        party=t.party.name,
        operator=t.operator.name,
        agreement=t.agreement,
        direction=t.direction,
        service=t.service,
        equipment=t.equipment,
        purpose=t.purpose,
        start=str(t.start),
        end=str(t.end),
        calendar=t.calendar.code if t.calendar_id else "",
        calendar_revision=t.calendar.version if t.calendar_id else None,
        currency=t.currency,
        method=t.method,
        trigger=t.trigger,
        free=t.free,
        terms=t.terms,
        tiers=t.tiers,
        allocation=t.allocation,
        charges=t.charges,
        digest=canonical_digest(t.evidence, t.decision, t.reviewer_id),
    )


def waiver_valid(w):
    r, t = w.stay, w.tariff
    ensure(not r.debits.filter(active=True, bill__tariff=t).exists(), "已用于结算，请先核对账单。")
    applies(t, r)
    ensure(
        getattr(r, t.trigger) <= w.start < w.end <= (r.ended or timezone.now()),
        "停计区间须在已发生的合同计时时间内。",
    )
    ensure(
        not r.waivers.filter(tariff=t, state__in=PENDING, start__lt=w.end, end__gt=w.start)
        .exclude(pk=w.pk)
        .exists(),
        "已有停计记录覆盖该时段。",
    )


def exclude(board, t, d):
    w = board.add(RailWaiver, "RWA", tariff=t, author=board.req.member, **d)
    waiver_valid(w)
    request_action(board.req, route(WAIVERS, w.pk), "rail-pause", w.number + " · 核对铁路停计依据")
    revise(w.stay)
    return WAIVERS, w


def verify(board, w, d):
    independent(board, w)
    ok = d["decision"] == "accept"
    if ok:
        waiver_valid(w)
    revise(
        w, state="active" if ok else "rejected", reviewer=board.req.member, decision=d["evidence"]
    )
    revise(w.stay)
    resolve_action(board.req, route(WAIVERS, w.pk), "rail-pause", w.state)


def withdraw(board, w, d):
    ensure(
        not w.stay.debits.filter(active=True, bill__tariff=w.tariff).exists(), "请先核对相关结算。"
    )
    revise(w, state="retired", reason=d["evidence"])
    revise(w.stay)
    resolve_action(board.req, route(WAIVERS, w.pk), "rail-pause", w.state)

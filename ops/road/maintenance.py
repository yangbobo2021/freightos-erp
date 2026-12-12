# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ..access import LEADS, record_event, revise
from ..boards.base import command, group, label, link, page, register, route, stamp, state, table
from ..boards.duties import request_action, resolve_action
from ..boards.forms import choice, day, instant, proof, ref, text
from ..boards.freight import amount_text as num
from ..boards.freight import ensure, qty
from ..dossiers.common import chronological
from . import common as c
from .availability import free
from .models import FleetService, RoadReading, ServiceFinding

ACTIONS = {
    "plan": "预约|Booked",
    "open": "停驶|Off road",
    "report": "完工申报|Work submitted",
    "return": "返修|Returned",
    "release": "验收|Accepted",
    "void": "取消|Cancelled",
}
KM = qty("km", "当前累计里程 km|Odometer km", "0")
DATE = day("inspect_by", "下次复检不晚于|Next inspection by")
DUE = qty("service_km", "下次保养累计里程 km|Next service at km", required=False)


def verify_due(asset, at, inspect_by, km, service_km):
    ensure(c.local(asset.fleet, at) <= inspect_by, "复检日期不能早于本次实绩。")
    ensure(service_km is None or service_km > km, "下次保养里程须大于当前读数。")


def refresh_due(board, asset):
    path = route(c.VEHICLES, asset.pk)
    resolve_action(board.req, path, "fleet-due", "已更新检修记录")
    urgent = asset.service_km is not None and asset.km >= asset.service_km
    request_action(
        board.req,
        path,
        "fleet-due",
        asset.number + " · 核对复检和保养时限",
        due=timezone.localdate() if urgent else asset.inspect_by - timedelta(days=7),
        urgent=urgent,
    )


def reading(board, asset, at, km, evidence, source, reference="", fuel="", energy=0):
    chronological(at, asset.last_at)
    ensure(km >= asset.km, "里程不可倒退。")
    ensure(bool(fuel) == bool(energy), "能源种类和用量须同时填写。")
    rec = board.add(
        RoadReading,
        asset=asset,
        actor=board.req.member,
        km=km,
        at=at,
        distance=km - asset.km,
        source=source,
        reference=reference,
        fuel=fuel,
        energy=energy or 0,
        evidence=evidence,
    )
    if source != "initial":
        revise(asset, km=km, last_at=at)
    if (asset.service_km is not None and asset.km >= asset.service_km) or source == "initial":
        refresh_due(board, asset)
    record_event(board.req, rec, "fleet_reading", asset=asset.number, km=num(km), source=source)
    return rec


def detail(board, r, kind, at, evidence, **kw):
    board.add(
        ServiceFinding, service=r, actor=board.req.member, kind=kind, at=at, evidence=evidence, **kw
    )


def notify(board, r):
    if r.state in ("planned", "open"):
        from .shifts import asset_change

        asset_change(board, r.asset)
    path = route(c.SERVICES, r.pk)
    resolve_action(board.req, path, "fleet-service", r.state)
    if r.state in ("closed", "void"):
        return
    task = {"review": "独立复核检修", "planned": "安排检修停驶", "open": "跟进检修停驶"}[r.state]
    request_action(
        board.req,
        path,
        "fleet-service",
        r.number + " · " + task,
        urgent=r.state != "planned",
        due=c.local(r.asset.fleet, r.start) if r.state == "planned" else None,
    )


def defect(board, asset, at, topic, responsible, evidence, kind="repair"):
    chronological(at)
    ensure(kind in ("repair", "recall"), "请核对故障类型。")
    r = board.add(
        FleetService,
        "MX",
        asset=asset,
        kind=kind,
        state="open",
        author=board.req.member,
        start=at,
        began=at,
        last_at=at,
        topic=topic,
        responsible=responsible,
        evidence=evidence,
    )
    detail(board, r, "open", at, evidence)
    revise(asset)
    notify(board, r)
    return r


@register
class Service(c.RoadBoard):
    slug = c.SERVICES
    title = "检修与停驶|Vehicle maintenance"
    subtitle = "安排检修，跟踪故障、返修、独立验收和复检期限。|Plan maintenance, track defects, rework, release and next inspection."
    noun = "检修|Maintenance"
    model = FleetService
    select = ("asset__fleet", "author__user")
    states = c.MAINTENANCE
    columns = [
        "单号|Job",
        "车辆或设备|Asset",
        "类型|Reason",
        "开始|Start",
        "计划结束|Due back",
        "状态|Status",
    ]
    search = (
        "number",
        "asset__registration",
        "asset__code",
        "topic",
        "responsible",
        "asset__fleet__code",
    )
    filters = {"asset": "asset_id", "fleet": "asset__fleet_id"}

    def row(self, r):
        return [
            link(r, self.slug, hint=r.topic),
            c.plate(r.asset),
            label(c.SERVICE_TYPES[r.kind]),
            stamp(r.start),
            stamp(r.end),
            state(r.state, self.states),
        ]

    def display(self, r):
        return page(
            group(
                "检修安排|Maintenance",
                [
                    ("车辆或设备|Asset", c.plate(r.asset)),
                    ("类型|Type", label(c.SERVICE_TYPES[r.kind])),
                    ("内容|Scope", r.topic),
                    ("处理单位|Assigned to", r.responsible),
                    ("开始|Start", stamp(r.start)),
                    ("计划结束|Planned end", stamp(r.end)),
                    ("实际停驶|Taken off road", stamp(r.began)),
                    ("验收时间|Released", stamp(r.returned)),
                    ("登记人|Reported by", r.author.user.username),
                    ("依据|Evidence", r.evidence),
                    ("处理|Outcome", r.reason),
                ],
            ),
            table(
                "处理与验收|Findings",
                [
                    "动作|Action",
                    "时间|At",
                    "记录人|By",
                    "说明|Notes",
                    "里程 km|Odometer",
                    "复检日|Next date",
                    "下次保养 km|Service km",
                    "依据|Evidence",
                ],
                [
                    [
                        label(ACTIONS[x.kind]),
                        stamp(x.at),
                        x.actor.user.username,
                        x.details,
                        num(x.km),
                        str(x.inspect_by or ""),
                        num(x.service_km),
                        x.evidence,
                    ]
                    for x in r.findings.select_related("actor__user").order_by("pk")
                ],
            ),
            extra=dict(state=r.state, attempts=r.attempts),
        )

    @command(
        "new",
        "登记检修或故障|Schedule or report",
        [
            ref("asset", "车辆或设备|Asset", c.vehicles(active=False)),
            choice("kind", "类型|Type", c.SERVICE_TYPES),
            instant("start", "计划开始或异常发生时间|Planned start or defect time"),
            instant("end", "仅预约填写结束时间|End for planned work", False),
            text("topic", "事项|Scope", 240),
            text("responsible", "处理单位|Assigned to", 140),
            proof(),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        asset = d["asset"]
        if d["kind"] in ("repair", "recall"):
            ensure(not d.pop("end"), "故障或召回状态持续到独立验收。")
            return defect(self, at=d.pop("start"), **d)
        now = timezone.now()
        ensure(now <= d["start"] and d["end"] and d["start"] < d["end"], "请核对未来检修时段。")
        ensure(free(asset, d["start"], d["end"]), "设备检修时段重叠或尚未放行。")
        r = self.add(FleetService, "MX", state="planned", author=self.req.member, last_at=now, **d)
        detail(self, r, "plan", now, r.evidence)
        revise(asset)
        notify(self, r)
        return r

    @command(
        "void",
        "取消检修预约|Cancel booking",
        [proof()],
        roles=LEADS,
        when=lambda r: r.state == "planned",
        style="danger",
    )
    def void(self, r, d):
        now = timezone.now()
        revise(r, state="void", reason=d["evidence"], last_at=now)
        detail(self, r, "void", now, d["evidence"])
        revise(r.asset)
        notify(self, r)

    @command(
        "begin",
        "实际停驶|Take off road",
        [instant("at", "停驶时间|Actual start"), proof()],
        when=lambda r: r.state == "planned",
        style="primary",
    )
    def begin(self, r, d):
        at = d["at"]
        chronological(at, r.last_at)
        revise(r, state="open", began=at, last_at=at)
        detail(self, r, "open", at, d["evidence"])
        revise(r.asset)
        notify(self, r)

    @command(
        "report",
        "提交完工记录|Submit work",
        [
            instant("at", "完工时间|Completed"),
            KM,
            DATE,
            DUE,
            proof("处理记录|Work done", "details"),
            proof("检修报告与依据|Work report"),
        ],
        when=lambda r: r.state == "open",
        style="primary",
    )
    def report(self, r, d):
        at = d["at"]
        chronological(at, r.last_at)
        verify_due(r.asset, at, d["inspect_by"], d["km"], d["service_km"])
        ensure(not r.asset.service_km or d["service_km"], "请确认下次保养里程。")
        reading(self, r.asset, at, d["km"], d["evidence"], "service", r.number)
        detail(self, r, "report", **d)
        revise(r, state="review", attempts=r.attempts + 1, last_at=at)
        notify(self, r)

    @command(
        "review",
        "独立验收|Inspect work",
        [
            choice(
                "decision",
                "结果|Result",
                {"return": "退回返修|Rework", "release": "接受报告|Accept"},
            ),
            proof("验收依据|Inspection evidence"),
        ],
        roles=LEADS,
        when=lambda r: r.state == "review",
    )
    def review(self, r, d):
        now = timezone.now()
        asset = r.asset
        record = r.findings.filter(kind="report").latest("id")
        ensure(
            not r.findings.filter(kind="report", actor=self.req.member).exists(),
            "请由未提交完工记录的主管验收。",
        )
        if d["decision"] == "release":
            ensure(
                asset.km == record.km and asset.last_at <= record.at,
                "设备已有新里程记录，请退回重新核对。",
            )
            verify_due(asset, now, record.inspect_by, record.km, record.service_km)
            revise(asset, inspect_by=record.inspect_by, service_km=record.service_km)
            refresh_due(self, asset)
            revise(r, state="closed", returned=now, reason=d["evidence"], last_at=now)
        else:
            revise(r, state="open", reason=d["evidence"], last_at=now)
        detail(self, r, d["decision"], now, d["evidence"])
        notify(self, r)

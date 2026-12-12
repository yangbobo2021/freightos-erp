# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..access import LEADS, record_event, revise
from ..boards.base import command, route
from ..boards.duties import request_action, resolve_action
from ..boards.forms import choice, instant, proof, ref, text
from ..boards.freight import PARTIES, ensure
from . import forecast, manifest
from .capacity import PORTS, QUEUED
from .forecast import Forecasts
from .models import ACTIVE, CallLog, PortStay, VisitService
from .schedule import current, edition
from .space import notify_change

ORDER = ["planned", "arrived", "alongside", "operations", "completed", "sailed"]
EVENTS = {
    "arrived": "到港|Arrival",
    "alongside": "靠泊|Alongside",
    "operations": "开工|Operations start",
    "completed": "完工|Operations complete",
    "sailed": "离港|Departure",
}
BASIS = {
    "estimated": "预计|Estimated",
    "requested": "请求|Requested",
    "planned": "确认|Confirmed",
    "actual": "实际|Actual",
}
SERVICES = {
    "ordered": "待服务|Ordered",
    "started": "服务中|In progress",
    "finished": "已完成|Finished",
    "cancelled": "已撤销|Cancelled",
}
STEPS = {
    "started": "开始服务|Service start",
    "finished": "结束服务|Service completion",
    "cancelled": "撤销委托|Cancellation",
}
SOURCE = [text("source", "来源单位|Source"), proof("原始凭据|Source evidence")]
TIMED = [instant("at", "事件时间|Event time"), *SOURCE]


def live(c):
    return current(c.voyage) and c.state in ORDER[:-1]


def following(c):
    return ORDER[ORDER.index(c.state) + 1]


def history(board, c, event, timing, d, service=None):
    start = c.log.filter(event=event, service=service).first()
    if timing == "planned":
        request = c.log.filter(event=event, service=service, timing="requested").first()
        ensure(
            request and request.at == d["at"],
            "确认时间须匹配最近一次请求；若时间改变，请先登记新请求。",
        )
    if timing == "actual":
        ensure(d["at"] <= timezone.now(), "实际事件时间不能晚于现在。")
    if start:
        ensure(start.timing != "actual", "已登记实际时刻。")
        ensure(
            (timing, d["at"], d["source"], d["evidence"])
            != (start.timing, start.at, start.source, start.evidence),
            "重复动态。",
        )
    board.add(
        CallLog,
        call=c,
        actor=board.req.member,
        event=event,
        timing=timing,
        at=d["at"],
        source=d["source"],
        evidence=d["evidence"],
        service=service,
    )


def preceding(c):
    return c.voyage.calls.filter(seq__lt=c.seq).exclude(state="omitted").order_by("-seq").first()


def finish(c, at):
    ensure(
        not c.loading.filter(state__in=(*QUEUED, "accepted")).exists(),
        "请先完成待装委托和所有未处理的候补、改船。",
    )
    ensure(
        not c.discharging.filter(state__in=("accepted", "loaded")).exists(),
        "请核对全部到港卸货记录。",
    )
    ensure(
        not c.tallies.filter(at__gt=at).exclude(stage="delivery").exists(), "完工时间早于理货记录。"
    )
    ensure(not c.interruptions.filter(end__gt=at).exists(), "停时晚于完工。")
    ensure(
        not c.tallies.filter(resolution="")
        .exclude(exceptions="")
        .exclude(stage="delivery")
        .exists(),
        "请先核实装卸差异。",
    )


def advance(board, c, d):
    at = d["at"]
    event = following(c)
    v = c.voyage
    if event == "arrived":
        previous = preceding(c)
        if previous:
            ensure(previous.sailed and previous.sailed < at, "请核实上一实际挂靠的离港时刻。")
    else:
        ensure(at >= getattr(c, c.state), "下一时刻不能早于上一节点。")
    if event == "operations":
        manifest.require(c, "arrival", at)
    if event == "completed":
        finish(c, at)
    if event == "sailed":
        finish(c, at)
        ensure(
            not c.services.filter(state__in=("ordered", "started")).exists(),
            "请先核实委托服务的完成或撤销。",
        )
        ensure(not c.services.filter(finished__gt=at).exists(), "离港时刻早于服务结束。")
        manifest.require(c, "arrival", at)
        manifest.require(c, "departure", at)
    history(board, c, event, "actual", d)
    revise(c, state=event, **{event: at})
    status = "sailing"
    if event == "sailed":
        forecast.measure(c)
        if not v.calls.exclude(state__in=["omitted", "sailed"]).exists():
            status = "complete"
    revise(v, state=status)
    record_event(board.req, v, "port_event", port=c.port, seq=c.seq, event=event, at=at)


def pending_services(c):
    return c.services.filter(state__in=("ordered", "started"))


class Events(Forecasts):
    def stamp_fields(self, c):
        return [
            choice(
                "event",
                "下一实际节点|Next actual event",
                {following(c): EVENTS[following(c)]},
                default=following(c),
            ),
            *TIMED,
        ]

    @command(
        "progress",
        "登记实际港口事件|Record actual event",
        "stamp_fields",
        when=live,
        style="primary",
    )
    def progress(self, c, d):
        advance(self, c, d)

    def negotiation(self, c):
        return [
            choice(
                "event", "事件|Event", {k: EVENTS[k] for k in ORDER[ORDER.index(c.state) + 1 :]}
            ),
            choice(
                "timing",
                "时间类型|Type",
                {k: BASIS[k] for k in ("estimated", "requested", "planned")},
            ),
            *TIMED,
        ]

    @command(
        "time",
        "更新港口安排|Negotiate times",
        "negotiation",
        when=live,
        help="记录预计或请求时间。确认时间须与同一事件的最新请求相符。当地时间与时区见挂靠资料。|A confirmed plan must match the latest requested time for that event.",
    )
    def propose(self, c, d):
        ensure(c.state == "planned" or d["at"] >= getattr(c, c.state), "事件时间早于最近实际节点。")
        history(self, c, d["event"], d["timing"], d)

    @command(
        "service",
        "委托港口服务|Order port service",
        [
            text("name", "服务内容|Service"),
            ref("vendor", "服务提供方|Provider", PARTIES),
            text("reference", "委托号|Order number", 100),
            proof("服务委托凭据|Appointment"),
        ],
        when=live,
    )
    def service(self, c, d):
        ensure(not c.services.filter(reference=d["reference"]).exists(), "本挂靠的服务单号重复。")
        svc = self.add(VisitService, call=c, **d)
        request_action(
            self.req,
            route(PORTS, c.pk),
            "service-" + str(svc.pk),
            "核对港口服务 · " + svc.reference,
            c.port,
            owner=self.req.member,
            due=timezone.localdate(c.etd),
            urgent=False,
        )

    def service_fields(self, c):
        return [
            choice(
                "service",
                "委托|Order",
                {s.pk: s.reference + " · " + s.name for s in pending_services(c)},
            ),
            choice("event", "事件|Event", STEPS),
            choice("timing", "时间类型|Type", BASIS),
            *TIMED,
        ]

    @command(
        "update-service",
        "核对港口服务|Update port service",
        "service_fields",
        when=lambda c: live(c) and pending_services(c).exists(),
    )
    def update_service(self, c, d):
        s = c.services.get(pk=d["service"])
        key = d["event"]
        at = d["at"]
        if key == "cancelled":
            ensure(s.state == "ordered" and d["timing"] == "actual", "只有尚未开始的服务可以撤销。")
        elif key == "started":
            ensure(s.state == "ordered", "服务已开始。")
        elif d["timing"] == "actual":
            ensure(s.started and at >= s.started, "请先核对服务开始时间。")
        history(self, c, key, d["timing"], d, s)
        if d["timing"] == "actual":
            revise(s, state=key, receipt=d["evidence"], **({key: at} if key != "cancelled" else {}))
            if key in ("finished", "cancelled"):
                resolve_action(self.req, route(PORTS, c.pk), "service-" + str(s.pk), d["evidence"])

    @command(
        "stop",
        "登记作业停时|Record stoppage",
        [
            instant("start", "停工时间|Stopped"),
            instant("end", "复工时间|Resumed"),
            text("reason", "原因|Reason", 160),
            proof("停时凭据|Statement"),
        ],
        when=lambda c: c.state == "operations",
    )
    def stop(self, c, d):
        start, end = d["start"], d["end"]
        ensure(c.operations <= start < end <= timezone.now(), "请核对作业与停时区间。")
        ensure(
            not c.interruptions.filter(start__lt=end, end__gt=start).exists(),
            "停时与已登记记录重叠。",
        )
        ensure(
            not c.tallies.filter(at__gte=start, at__lt=end).exclude(stage="delivery").exists(),
            "停时覆盖已确认的装卸作业。",
        )
        self.add(PortStay, call=c, actor=self.req.member, **d)

    @command(
        "omit",
        "登记跳港|Omit call",
        [proof("跳港决定与授权|Omission evidence")],
        roles=LEADS,
        when=lambda c: live(c) and c.state == "planned",
        style="danger",
    )
    def omit(self, c, d):
        v = c.voyage
        ensure(
            not c.loading.filter(state__in=ACTIVE).exists()
            and not c.discharging.filter(state__in=ACTIVE).exists(),
            "请先处理本港装卸业务。",
        )
        ensure(
            not pending_services(c).exists()
            and not c.manifests.exclude(state__in=("withdrawn", "rejected")).exists(),
            "请先核实全部服务和舱单撤销回执。",
        )
        remaining = v.calls.exclude(pk=c.pk).exclude(state="omitted")
        ensure(
            remaining.values("port").order_by().distinct().count() >= 2,
            "剩余航程不足，请核查取消航次。",
        )
        revise(c, state="omitted")
        status = v.state if remaining.exclude(state="sailed").exists() else "complete"
        edition(self, v, "omit", d["evidence"], state=status)
        notify_change(self, v, d["evidence"])
        for flow in manifest.FLOW:
            resolve_action(self.req, route(PORTS, c.pk), "manifest-" + flow, d["evidence"])

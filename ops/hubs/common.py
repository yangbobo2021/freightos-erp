# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.db.models import Sum
from django.utils import timezone

from ..access import OPERATIONS, record_event, revise
from ..boards.base import Board, route
from ..boards.forms import Lookup
from ..boards.freight import CATEGORIES, MODES, ensure
from ..models import Role, Stage
from ..movement import REVIEWED, Category, Mode
from .models import Passage, ServiceRun, Station

CREW = (*OPERATIONS, Role.DISPATCH)
RECEIVING = (*CREW, Role.WAREHOUSE)
CONTROL = {
    k: v for k, v in CATEGORIES.items() if k in REVIEWED or k in (Category.BONDED, Category.FRESH)
}
TRANSPORT = {k: v for k, v in MODES.items() if k != Mode.MULTIMODAL}
STATIONS = Lookup(
    Station,
    ("code", "name", "place", "agent__name"),
    lambda r: f"{r.code} · {r.place} · {r.name}",
    {"state": "open"},
)
RUNS = Lookup(
    ServiceRun,
    ("number", "carrier", "service", "start__code", "end__code"),
    lambda r: (
        f"{r.number} · {r.service} · {r.start.code} → {r.end.code} · {timezone.localtime(r.depart):%m-%d %H:%M}"
    ),
    lambda q, r, o: q.filter(state="open").select_related("start", "end"),
)
PASSAGES = {
    "reserved": "待启运|Reserved",
    "sent": "在途|En route",
    "hold": "到站异常|On hold",
    "done": "已交接|Received",
    "void": "已撤销|Withdrawn",
}
PLANS = {
    "reserved": "已配载|Reserved",
    "transit": "在途|In transit",
    "hold": "交接异常|Exception",
    "missed": "待改配|Missed connection",
    "done": "完成交接|Handed over",
    "void": "作废|Void",
}
MEASURES = ("件数|Pieces", "毛重 kg|Gross kg", "体积 m³|Volume m³")
POLICY = {
    "reliable": "保守接驳|Buffer for delay",
    "fast": "最早到达|Earliest arrival",
    "few": "最少换装|Fewest transfers",
}


class HubBoard(Board):
    module = "hubs"
    write = CREW


def path(plan):
    return route("hub-plans", plan.pk)


def active(job):
    return job.hub_plans.exclude(state="void").exists()


def protect(job, data):
    if job and active(job):
        fields = (
            "customer",
            "origin",
            "destination",
            "mode",
            "direction",
            "packages",
            "weight",
            "volume",
            "ready_on",
            "category",
            "quantity",
            "equipment",
        )
        ensure(
            not any(k in data and data[k] != getattr(job, k) for k in fields),
            "该票已预留枢纽运力，不能更改线路、客户或货量。",
        )


def guard_step(job, target, day):
    if target in (Stage.LOADED, Stage.DEPARTED) and job.hub_plans.exists():
        from ..freight import verify_legs

        verify_legs(job)
        ensure(not job.hub_plans.filter(state="missed").exists(), "请先重排已取消的枢纽班次。")
    if target not in (Stage.CANCELLED, Stage.ARRIVED):
        return
    plan = job.hub_plans.exclude(state="void").first()
    if not plan:
        return
    ensure(target != Stage.CANCELLED, "请先撤销枢纽预留。")
    ensure(plan.state == "done", "请先完成所有站点交接和差异处置。")
    last = current(plan)[-1]
    if day:
        ensure(day >= timezone.localdate(last.leg.arrived_at), "到达日期早于末站到货。")


def current(plan):
    return list(
        plan.passages.exclude(state="void")
        .select_related("leg", "run__start", "run__end")
        .order_by("leg__sequence")
    )


def required(job):
    cats = set(job.cargo_lines.filter(void_reason="").values_list("category", flat=True))
    return (cats | {job.category}).intersection(CONTROL)


def committed(runs, exclude=None):
    q = Passage.objects.filter(run__in=runs).exclude(state="void")
    if exclude is not None:
        q = q.exclude(plan=exclude)
    return {
        x[0]: x[1:]
        for x in q.values("run_id")
        .annotate(
            units=Sum("plan__shipment__packages"),
            gross=Sum("plan__shipment__weight"),
            space=Sum("plan__shipment__volume"),
        )
        .values_list("run_id", "units", "gross", "space")
    }


def residual(run, used):
    return tuple(
        y - x
        for x, y in zip(
            used.get(run.pk, (0, 0, 0)), (run.capacity, run.weight, run.volume), strict=True
        )
    )


def fits(job, run, used):
    return all(
        x <= y
        for x, y in zip((job.packages, job.weight, job.volume), residual(run, used), strict=True)
    )


def available(run, required):
    return run.state == "open" and all(
        s.state == "open" and s.agent.active and required.issubset(s.controlled)
        for s in (run.start, run.end)
    )


def ready_at(p):
    return p.released_at + timedelta(minutes=p.run.end.transfer)


def touch(req, job, key, **values):
    revise(job)
    record_event(req, job, key, job.number, **values)

# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..boards.base import command, label, link, state, table
from ..boards.forms import Lookup, choice, count, lines, proof, ref
from ..boards.freight import amount_text as num
from ..planning import SNAPSHOT
from . import common as c
from . import paths, routing
from .models import RailLoad, RailTrain

TRAINS = Lookup(
    RailTrain,
    ("number", "service", "reference", "carrier__name", "origin__code", "destination__code"),
    lambda r: (
        f"{r.service} · {r.reference} · {r.origin.code} → {r.destination.code} · {c.here(r.origin, r.departs)}"
    ),
    lambda q, req, obj: q.filter(state="open").select_related("origin", "destination"),
)
OPTIONS = [
    choice("policy", "路径偏好|Routing objective", paths.POLICIES, default="robust"),
    count("slack", "额外衔接分钟|Additional buffer (min)", 0, 10080, default=0),
    lines(
        "trains",
        "限定班列|Use these trains only",
        [ref("train", "班列|Service", TRAINS)],
        lo=0,
        hi=6,
        hint="留空比较可达路径，指定时按先后顺序列出全部班列。|Leave blank to compare routes. To pin a path, list every train in order.",
    ),
]
PLAN_STATES = {
    "active": "预留|Reserved",
    "moving": "运输中|Moving",
    "done": "完成|Completed",
    "void": "撤回|Withdrawn",
    "interrupted": "中断|Interrupted",
}
LOAD_STATES = {
    "planned": "预留|Reserved",
    "loaded": "装车|Loaded",
    "moving": "运输中|In transit",
    "unloaded": "卸车|Unloaded",
    "held": "等待改配|Awaiting relief",
    "void": "撤回|Withdrawn",
}


def reservations(r):
    choices = list(r.plans.select_related("actor__user").order_by("-pk"))
    if not choices:
        return []
    active = (
        RailLoad.objects.filter(hop__plan__order=r)
        .exclude(state="void")
        .select_related(
            "hop__train", "hop__first__station", "hop__last__station", "slot__wagon", "lot"
        )
        .order_by("hop__seq", "slot__position", "lot__mark")
    )
    return [
        table(
            "承运安排|Rail plan",
            [
                "段|Leg",
                "班列|Service",
                "发站|From",
                "发车 · 当地|Departure · local",
                "到站|To",
                "到达 · 当地|Arrival · local",
                "批次|Lot",
                "车号|Wagon",
                "衔接|Transfer",
                "状态|State",
            ],
            [
                [
                    x.hop.seq,
                    c.train(x.hop.train),
                    c.station(x.hop.first.station),
                    c.here(x.hop.first.station, x.hop.first.end),
                    c.station(x.hop.last.station),
                    c.here(x.hop.last.station, x.hop.last.start),
                    x.lot.mark,
                    c.wagon(x.slot.wagon),
                    label(routing.TRANSFERS[x.transfer]),
                    state(x.state, LOAD_STATES),
                ]
                for x in active
            ],
        ),
        table(
            "决策历史|Decision history",
            [
                "安排号|Plan",
                "目标|Objective",
                "里程 km|Distance km",
                "样本不足段|Limited data",
                "晚点缺口 分|Projected gap min",
                "调度|Planner",
                "依据|Reason",
                "状态|State",
                "撤回|Withdrawal",
            ],
            [
                [
                    p.number,
                    label(paths.POLICIES[p.policy]),
                    p.analysis["metrics"]["km"],
                    p.analysis["metrics"]["unknown"],
                    p.analysis["metrics"]["shortfall"],
                    p.actor.user.username,
                    p.evidence,
                    state(p.state, PLAN_STATES),
                    p.reason,
                ]
                for p in choices
            ],
        ),
    ]


def cargo(train):
    active = (
        RailLoad.objects.filter(hop__train=train)
        .exclude(state="void")
        .select_related(
            "hop__first__station", "hop__last__station", "slot__wagon", "lot__order", "lot__box"
        )
        .order_by("hop__first__seq", "slot__position", "lot__mark")
    )
    return table(
        "班列货载|Train loads",
        [
            "委托|Booking",
            "上货|From",
            "卸货|To",
            "批次|Lot",
            "车序|Position",
            "车号|Wagon",
            "箱号|Container",
            "含箱 kg|Gross kg",
            "状态|State",
        ],
        [
            [
                link(x.lot.order, c.BOOKINGS),
                c.station(x.hop.first.station),
                c.station(x.hop.last.station),
                x.lot.mark,
                x.slot.position,
                c.wagon(x.slot.wagon),
                x.lot.box.code if x.lot.box_id else "",
                num(x.lot.gross),
                state(x.state, LOAD_STATES),
            ]
            for x in active
        ],
    )


class PathActions(c.RailBoard):
    @command(
        "routes",
        "联算路径与配载|Find routes & wagons",
        OPTIONS,
        roles=c.DISPATCH,
        when=lambda r: r.state == "confirmed",
        style="ai",
        preview=True,
    )
    def routes(self, r, d):
        return routing.recommend(self, r, d)

    @command(
        "allocate",
        "确认铁路配载|Confirm routing",
        [SNAPSHOT, proof("择案依据|Selection reason")],
        roles=c.DISPATCH,
        when=lambda r: r.state == "confirmed",
    )
    def allocate(self, r, d):
        routing.approve(self, r, d)

    @command(
        "unplan",
        "撤回铁路配载|Release plan",
        [proof()],
        roles=c.DISPATCH,
        when=lambda r: r.state == "planned",
        style="danger",
    )
    def unplan(self, r, d):
        routing.rollback(self, r, d)

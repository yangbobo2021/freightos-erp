# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import LEADS, revise
from ..boards.base import (
    command,
    external,
    group,
    label,
    link,
    note,
    page,
    register,
    stamp,
    state,
    table,
)
from ..boards.duties import resolve_action
from ..boards.forms import Lookup, choice, count, instant, lines, proof, ref, text
from ..models import Shipment, Stage
from . import custody, routing
from .common import (
    MEASURES,
    PASSAGES,
    PLANS,
    POLICY,
    RUNS,
    TRANSPORT,
    HubBoard,
    current,
    path,
    ready_at,
    touch,
)
from .models import HubPlan
from .services import endpoint

DRAFT = Lookup(
    Shipment,
    ("number", "hbl", "customer_name", "reference"),
    lambda j: f"{j.number} · {j.origin} → {j.destination} · {j.customer_name}",
    {"stage__in": (Stage.DRAFT, Stage.BOOKED)},
)
NEW = ref("shipment", "待安排单票|Shipment", DRAFT)
RESERVE = [
    lines("route", "联运班次|Itinerary", [ref("run", "班次|Service", RUNS)], hi=100),
    proof("配载与改配依据|Routing approval"),
    text("snapshot", "选线版本|Route version", 64, False, readonly=True),
]


def windows(plan=None):
    first = None
    if plan:
        prefix = [p for p in current(plan) if p.state == "done"]
        first = max(ready_at(prefix[-1]), prefix[-1].run.arrive) if prefix else plan.ready
    return [
        instant("ready", "可发运时间|Available from", default=first),
        instant("deadline", "最晚到站|Arrive by", False, default=plan.deadline if plan else None),
        choice(
            "policy", "选择依据|Preference", POLICY, default=plan.policy if plan else "reliable"
        ),
    ]


def adjustable(p):
    return (
        p.state in ("reserved", "missed", "transit")
        and not p.passages.filter(state="sent").exists()
    )


@register
class Plans(HubBoard):
    model = HubPlan
    slug = "hub-plans"
    title = "联运计划|Transfer plans"
    noun = "计划|Plan"
    subtitle = "根据接驳、容量与历史到站选线，处理改配和到站异常。|Plan connections with history, rebook missed runs and resolve discrepancies."
    columns = [
        "计划|Plan",
        "单票|Shipment",
        "货主|Customer",
        "起讫|Lane",
        "最晚到站|Due",
        "状态|State",
    ]
    search = (
        "number",
        "shipment__number",
        "shipment__customer_name",
        "shipment__hbl",
        "passages__run__service",
    )
    select = ("shipment",)
    filters = {
        "shipment": "shipment_id",
        "consol": "shipment__consol_id",
        "customer": (
            "shipment__customer_id",
            "passages__run__start__agent_id",
            "passages__run__end__agent_id",
        ),
    }
    states = PLANS

    def row(self, r):
        j = r.shipment
        return [
            link(r, self.slug),
            external(j, "shipments"),
            j.customer_name,
            f"{j.origin} → {j.destination}",
            stamp(r.deadline),
            state(r.state, self.states),
        ]

    def display(self, r):
        j = r.shipment
        rows = list(
            r.passages.select_related(
                "run__start__agent", "run__end__agent", "leg", "resolved_by__user"
            ).order_by("leg__sequence", "id")
        )
        from ..carriage import outturn

        notices = outturn.notices(j) if r.state == "done" else []
        if r.state == "missed":
            notices.append(
                note(
                    "接驳时间不足或班次取消，请改配未发出的运输段。|A transfer was missed or cancelled. Reroute the remaining legs.",
                    "warning",
                )
            )
        if r.state == "hold":
            notices.append(
                note(
                    "到站差异已冻结续运，请由另一位主管复核或退回重核。|Onward movement is on hold pending independent review or recount.",
                    "warning",
                )
            )
        sections = [
            group(
                "委托|Instruction",
                [
                    ("单票|File", external(j, "shipments")),
                    ("货主|Customer", j.customer_name),
                    ("货物|Goods", j.goods),
                    ("可发运|Available", stamp(r.ready)),
                    ("最晚到站|Due", stamp(r.deadline)),
                    ("策略|Preference", label(POLICY[r.policy])),
                    ("配载依据|Approval", r.evidence),
                    ("作废|Void", r.reason),
                ],
            ),
            table(
                "分段与接驳|Itinerary",
                [
                    "序|Leg",
                    "起点|From",
                    "终点|To",
                    "运输|Mode",
                    "班次|Run",
                    "计划发出|Departure",
                    "计划到站|Arrival",
                    "P75 分钟 / 样本|P75 min / n",
                    "状态|State",
                ],
                [
                    [
                        p.leg.sequence,
                        endpoint(p.run.start),
                        endpoint(p.run.end),
                        label(TRANSPORT[p.run.mode]),
                        link(p.run, "hub-runs", "service", p.run.number),
                        stamp(p.run.depart),
                        stamp(p.run.arrive),
                        f"+{p.forecast} / {p.sample}",
                        state(p.state, PASSAGES),
                    ]
                    for p in rows
                ],
            ),
            table(
                "交接与分拨|Transfers",
                [
                    "班次|Run",
                    "发送代理|Origin agent",
                    "到站代理|Destination agent",
                    "发出|Sent",
                    "到站|Received",
                    "可续运|Ready",
                    "核准件|Released",
                    "核准人|By",
                    "差异|Variance",
                    "凭据|Evidence",
                ],
                [
                    [
                        link(p.run, "hub-runs"),
                        p.run.start.agent.name,
                        p.run.end.agent.name,
                        stamp(p.leg.departed_at),
                        stamp(p.leg.arrived_at),
                        stamp(ready_at(p)) if p.released_at else "",
                        p.forwarded,
                        p.resolved_by.user.first_name if p.resolved_by_id else "",
                        p.reason,
                        p.resolution or p.evidence,
                    ]
                    for p in rows
                ],
            ),
        ]
        return page(
            *sections,
            notes=notices,
            metrics=list(zip(MEASURES, [j.packages, str(j.weight), str(j.volume)])),
            extra={
                "legs": [
                    {"id": p.leg_id, "run": p.run_id, "state": p.state, "released": p.forwarded}
                    for p in rows
                ]
            },
        )

    @command(
        "route",
        "智能选线|Find connections",
        [NEW, *windows()],
        create=True,
        preview=True,
        style="ai",
    )
    def search_routes(self, r, d):
        return routing.propose(self, d)

    @command(
        "new",
        "安排联运|Reserve itinerary",
        [NEW, *windows(), *RESERVE],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        return routing.reserve(self, d)

    def inputs(self, p):
        return windows(p)

    def options(self, p):
        return [*windows(p), *RESERVE]

    @command(
        "rebook", "重排后段|Find alternatives", "inputs", when=adjustable, preview=True, style="ai"
    )
    def next(self, p, d):
        return routing.propose(self, d, p)

    @command("change", "确认改配|Reroute", "options", when=adjustable)
    def change(self, p, d):
        return routing.reserve(self, d, p)

    @command(
        "void",
        "撤销预留|Release space",
        [proof()],
        when=lambda p: (
            p.state in ("reserved", "missed") and p.shipment.stage in (Stage.DRAFT, Stage.BOOKED)
        ),
    )
    def cancel(self, p, d):
        routing.withdraw(self, current(p), d["evidence"])
        revise(p, state="void", reason=d["evidence"])
        resolve_action(self.req, path(p), "missed", d["evidence"])
        touch(self.req, p.shipment, "hub_withdraw", plan=p.number, reason=d["evidence"])

    @command(
        "recount",
        "退回重核|Reopen for count",
        [proof()],
        when=lambda p: p.state == "hold",
        roles=LEADS,
    )
    def recount(self, p, d):
        custody.reopen(self, p, d)

    @command(
        "release",
        "差异核准|Resolve tally",
        [
            count("forwarded", "可交接件数|Released pieces"),
            instant("released", "核准时间|Release time"),
            proof("处置、追偿与授权凭证|Disposition, claim and authority"),
        ],
        roles=LEADS,
        when=lambda p: p.state == "hold",
    )
    def resolve(self, p, d):
        custody.resolve(self, p, d)

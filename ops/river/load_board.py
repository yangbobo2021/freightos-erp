# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..boards.base import command, label, stamp, table
from ..boards.forms import Lookup, choice, proof, ref, text
from ..boards.freight import amount_text as num
from . import capacity, fleet, routes
from . import common as c
from .models import RiverLoad, RiverVoyage

RUN = Lookup(
    RiverVoyage,
    ("number", "voyage", "reference", "formation__name"),
    lambda v: v.voyage + " · " + v.number,
    lambda q, req, r: (
        q.filter(formation__operator_id=r.operator_id, state="booked") if r else q.none()
    ),
)
SCOPE = [
    choice("policy", "优先目标|Priority", routes.POLICIES, default="few"),
    ref("run", "指定首程航次|First voyage", RUN, False),
    ref("via", "指定转船码头|Required interchange", c.TERMINAL, False),
]
LOADS = {
    "reserved": "预留|Reserved",
    "loaded": "在船|On vessel",
    "unloaded": "卸毕|Discharged",
    "removed": "撤回|Released",
}
PLANS = {
    "active": "在用|Active",
    "void": "撤回|Withdrawn",
    "done": "完成|Completed",
    "replaced": "更换|Replaced",
}


def plans(order):
    history = order.plans.order_by("-id")
    if not history.exists():
        return []
    assignments = (
        RiverLoad.objects.filter(hop__plan__order=order)
        .select_related(
            "hop__plan", "hop__first__terminal", "hop__last__terminal", "hop__run", "vessel", "lot"
        )
        .order_by("-hop__plan_id", "hop__seq", "pk")
    )
    return [
        table(
            "方案沿革|Allocation history",
            [
                "配载|Plan",
                "目标|Goal",
                "开始|Start",
                "预约卸毕|Scheduled",
                "含缓冲|Expected",
                "状态|State",
                "凭据|Authority",
                "撤回|Released",
            ],
            [
                [
                    x.number,
                    label(routes.POLICIES[x.policy]),
                    stamp(x.start),
                    stamp(x.end),
                    stamp(x.expected),
                    label(PLANS[x.state]),
                    x.evidence,
                    x.reason,
                ]
                for x in history
            ],
        ),
        table(
            "逐程配载|Cargo by leg",
            [
                "方案|Plan",
                "程|Leg",
                "航次|Voyage",
                "装|Load",
                "卸|Discharge",
                "样本|Samples",
                "缓冲 min|Delay min",
                "标记|Lot",
                "船号|Vessel",
                "状态|State",
            ],
            [
                [
                    x.hop.plan.number,
                    x.hop.seq,
                    c.voyage(x.hop.run),
                    c.terminal(x.hop.first.terminal),
                    c.terminal(x.hop.last.terminal),
                    x.hop.samples,
                    x.hop.delay,
                    x.lot.mark,
                    c.craft(x.vessel),
                    label(LOADS[x.state]),
                ]
                for x in assignments
            ],
        ),
    ]


def free_space(run, calls):
    if run.state not in ("booked", "moving", "done"):
        return []
    loads = capacity.occupation([run])[run.pk]
    boats = fleet.members(run.formation)
    inventory = capacity.Ledger(run, calls, boats, loads)
    rows = []
    for i, x in enumerate(calls[:-1]):
        for v in [None, *[s for s in boats if s.kind not in c.MOTORS]]:
            qty = inventory.remaining[v.pk if v else 0, x.seq]
            rows.append(
                [
                    x.seq,
                    c.terminal(x.terminal),
                    c.terminal(calls[i + 1].terminal),
                    c.craft(v) if v else label("全组|Contract"),
                    *[num(n) for n in qty],
                ]
            )
    return [
        table(
            "合同与逐船余量|Section inventory",
            [
                "站序|Call",
                "起|From",
                "讫|To",
                "范围|Applies to",
                "剩余 kg|Free kg",
                "非箱 m³|Loose m³",
                "TEU",
                "插座|Plugs",
            ],
            rows,
        ),
        table(
            "码头待分配|Remaining turnover",
            ["站序|Call", "码头|Terminal", "箱次|Moves", "非箱 kg|Other kg"],
            [
                [x.seq, c.terminal(x.terminal), *[num(n) for n in inventory.turnover[x.pk]]]
                for x in calls
            ],
        ),
        table(
            "在用配载|Committed lots",
            [
                "委托|Order",
                "货批|Lot",
                "箱号|Box",
                "装站序|Load",
                "卸站序|Land",
                "船舶|Vessel",
                "状态|Status",
            ],
            [
                [
                    c.order(x.lot.order),
                    x.lot.mark,
                    x.lot.code,
                    x.hop.first.seq,
                    x.hop.last.seq,
                    c.craft(x.vessel),
                    label(LOADS[x.state]),
                ]
                for x in loads
            ],
        ),
    ]


class LoadActions(c.RiverBoard):
    @command(
        "routes",
        "比较配载|Compare allocations",
        SCOPE,
        preview=True,
        style="ai",
        roles=c.DISPATCH,
        when=lambda r: r.state == "confirmed",
    )
    def routes(self, r, d):
        return routes.preview(self, r, d)

    @command(
        "assign",
        "预留配载|Reserve capacity",
        [
            *SCOPE,
            text("snapshot", "测算版本|Plan version", 64, readonly=True),
            proof("配载核实依据|Approved loading authority"),
        ],
        when=lambda r: r.state == "confirmed",
        roles=c.DISPATCH,
    )
    def assign(self, r, d):
        routes.reserve(self, r, d)

    @command(
        "unplan",
        "撤回配载|Release allocation",
        [proof()],
        when=lambda r: r.state == "planned",
        roles=c.DISPATCH,
        style="danger",
    )
    def unplan(self, r, d):
        routes.clear(self, r, d)

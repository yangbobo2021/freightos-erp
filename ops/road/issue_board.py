# SPDX-FileCopyrightText: 2026 yangbobo2021
from dataclasses import replace

from ..access import LEADS
from ..boards.base import (
    command,
    group,
    label,
    link,
    note,
    option,
    page,
    register,
    stamp,
    state,
    suggestions,
    table,
)
from ..boards.forms import choice, count, instant, proof, ref, text
from ..models import Role
from . import cartage, intake, matrix, places, plans, routing
from . import common as c
from . import recovery as a
from .models import RoadIssue

FIELDS = [
    instant("at", "实际决策时间|Decision time"),
    ref("matrix", "变更后路段版本|Updated road data", matrix.SELECT, False),
    instant("earliest", "恢复、重投或回送窗口开始|New receiving window", False),
    instant("deadline", "最迟交接完成|Complete by", False),
    count("duration", "本次交接分钟|Service minutes", 1, 1440, default=15),
    text("appointment", "新预约号|New appointment", 90, False),
    ref("via", "重投经停点|Redelivery staging site", places.LOCATIONS, False),
    count("dwell", "经停分钟|Staging minutes", 1, 1440, default=30),
    text("stage_ref", "经停预约号|Staging appointment", 90, False),
]


def result(d):
    return [
        group(
            "后续作业|Remaining work",
            [
                ("处理|Action", label(a.CHOICES[d["decision"]])),
                ("涉及余件|Pieces", d["affected"]),
                ("路段|Road data", d["matrix"]),
                ("预计离场|Leave site", stamp(d["at"])),
                ("预计收车|Return", stamp(d["finish"])),
                ("行程 km|Distance km", d["km"]),
                ("空驶 km|Empty km", d["empty"]),
                ("驾驶 min|Driving min", d["drive"]),
                ("余量 min|Slack min", d["slack"]),
                (
                    "后续估算（不含固定费）|Further costs excl. fixed",
                    d["currency"] + " " + d["cost"],
                ),
            ],
        ),
        table(
            "剩余站序|Remaining stops",
            ["场所|Site", "任务|Task", "件数|Pcs", "到达|ETA", "结束|End", "在车 kg|Load kg"],
            [
                [
                    v["target"],
                    label(routing.STOPS[v["record"]["kind"]]),
                    v["required"],
                    stamp(v["record"]["arrival"]),
                    stamp(v["record"]["end"]),
                    v["record"]["weight"],
                ]
                for v in d["itinerary"]
            ],
        ),
    ]


@register
class Issues(c.RoadBoard):
    model = RoadIssue
    slug = a.ISSUES
    title = "交接异常与重投|Handover issues"
    subtitle = "核对已交、在车和退回件数，重新计算后续路线。|Reconcile partial deliveries and recalculate remaining stops."
    noun = "异常单|Exception"
    read = (*c.INSPECT, Role.OPS, Role.SERVICE)
    write = LEADS
    states = {"open": "待处理|Open", "resolved": "已决定|Resolved"}
    select = (
        "run__shift",
        "run__plan__matrix",
        "stop__order",
        "stop__place",
        "reporter__user",
        "reviewer__user",
    )
    search = (
        "number",
        "stop__order__number",
        "stop__order__reference",
        "run__number",
        "stop__place__code",
        "run__shift__power__registration",
    )
    filters = {
        "run": "run_id",
        "order": "stop__order_id",
        "shipment": "stop__order__shipment_id",
        "customer": "stop__order__customer_id",
    }
    columns = [
        "异常单|Incident",
        "运次|Run",
        "地点|Site",
        "问题|Reason",
        "剩余件数|Balance",
        "发生|Reported",
        "状态|State",
    ]
    order = ("state", "at", "pk")

    def row(self, r):
        return [
            link(r, self.slug),
            r.run.number,
            r.stop.place.code,
            label(a.REASONS[r.kind]),
            r.pending,
            stamp(r.at),
            state(r.state, self.states),
        ]

    def display(self, r):
        s = r.stop
        desk = self.req.member.role in c.INSPECT
        return page(
            group(
                "现场情况|Incident",
                [
                    ("运次|Trip", link(r.run, plans.RUNS) if desk else r.run.number),
                    ("委托|Order", link(s.order, cartage.ORDERS) if s.order_id else ""),
                    ("站序|Stop", r.before["sequence"]),
                    ("站点|Site", s.place.code),
                    ("事件|Reason", label(a.REASONS[r.kind])),
                    ("本站已交|Handed over here", r.before["packages"]),
                    ("待处理件数|Pending", r.pending),
                    ("提出人|Reported by", r.reporter.user.username),
                    ("时间|Time", stamp(r.at)),
                    ("现场依据|Report", r.evidence),
                    ("处理|Decision", label(a.CHOICES[r.decision]) if r.decision else ""),
                    ("核准人|Reviewed by", r.reviewer.user.username if r.reviewer_id else ""),
                    ("核准时间|Reviewed", stamp(r.decided)),
                    ("处理依据|Authority", r.resolution),
                ],
            ),
            *(result(r.results) if r.results and desk else []),
            extra=dict(pending=r.pending, state=r.state, decision=r.decision),
        )

    @command(
        "compare",
        "比较恢复方案|Compare recovery options",
        FIELDS,
        style="ai",
        preview=True,
        when=lambda r: r.state == "open",
        help="填写已确认的收发窗口。重投须指定经停点。仅确认差额时可不填窗口。|Use confirmed receiving times. Redelivery needs staging. A shortage may be reconciled without a new slot.",
    )
    def compare(self, r, d):
        choices, errors = a.alternatives(self, r, d)
        options = []
        for key, signature, data in choices:
            n = data["affected"]
            options.append(
                option(
                    a.CHOICES[key],
                    [f"涉及 {n} 件，保留原交接证据", f"{n} pieces · previous handovers preserved"],
                    dict(**intake.references(d), snapshot=signature, decision=key),
                    result(data),
                )
            )
        warnings = [
            note(
                [
                    a.CHOICES[k].split("|")[0] + " · " + msg,
                    a.CHOICES[k].split("|")[1] + " · " + msg,
                ],
                "warning",
            )
            for k, msg in errors
        ]
        return suggestions(
            "resolve",
            options,
            "按当前里程和工时重算。部分交货后继续按整票重量预留。|Replays current mileage and duty time with full-order mass reserved after partial delivery.",
            warnings,
        )

    @command(
        "resolve",
        "核准恢复安排|Authorise recovery",
        [
            *[replace(x, readonly=True) for x in FIELDS],
            text("snapshot", "摘要|Digest", 64, readonly=True),
            choice("decision", "措施|Action", a.CHOICES, readonly=True),
            proof("客户、场地与异常处理授权依据|Customer, site and resolution authority"),
        ],
        style="hidden",
        when=lambda r: r.state == "open",
    )
    def resolve(self, r, d):
        a.apply(self, r, d)

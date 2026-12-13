# SPDX-FileCopyrightText: 2026 yangbobo2021
from dataclasses import replace

from ..access import LEADS
from ..boards.base import command, group, label, link, page, register, stamp, state, table
from ..boards.forms import choice, code, count, instant, proof, ref, text
from ..controls.registers import Reviewable
from . import common as c
from . import recovery as a
from . import routes
from .load_board import RUN
from .models import RiverRecovery
from .move_board import Handover

FIRST = replace(
    RUN,
    limit=lambda q, req, r: (
        q.filter(state="booked", formation__operator_id=r.order.operator_id) if r else q.none()
    ),
)
CONDITIONS = [
    choice("policy", "接续目标|Priority", routes.POLICIES, default="fast"),
    ref("run", "限定首航次|Replacement voyage", FIRST, False),
    ref("via", "指定后续转驳|Required interchange", c.TERMINAL, False),
]


def register_log(r):
    return (
        table(
            "甩载与接续|Reassignment history",
            [
                "编号|Report",
                "类别|Reason",
                "原计划|Previous",
                "接管点|Custody",
                "最晚到达|Latest arrival",
                "新计划|Replacement",
                "状态|Status",
            ],
            [
                [
                    link(x, a.BOARD),
                    label(a.KINDS[x.kind]),
                    x.previous.number,
                    c.terminal(x.terminal),
                    stamp(x.deadline),
                    x.replacement.number if x.replacement_id else "",
                    state(x.state, a.STATES),
                ]
                for x in r.recoveries.select_related(
                    "previous", "terminal", "replacement"
                ).order_by("-pk")
            ],
        )
        if r.recoveries.exists()
        else None
    )


class Disruption(Handover):
    @command(
        "disrupt",
        "登记甩载或误接|Report roll or missed connection",
        [
            choice("kind", "原因|Reason", a.KINDS),
            code("visit", "中断访问号|Interrupted visit", 100),
            *c.RECEIPT,
            text("custody", "保管人及存放位置|Custodian and location", 200),
            instant("ready", "接续就绪|Ready to resume"),
            instant("deadline", "核准最晚到达|Revised deadline"),
            count("transfers", "后续转驳上限|Remaining transfer limit", 0, 4, default=0),
            text("authority", "委托人及承运方指示|Principal and carrier instructions", 200),
        ],
        roles=c.OPS,
        when=lambda r: (
            r.state in ("planned", "moving") and not r.recoveries.filter(state="draft").exists()
        ),
    )
    def disrupt(self, r, d):
        return a.report(self, r, d)


@register
class Recoveries(c.RiverBoard):
    slug = a.BOARD
    title = "驳运甩载与接续|Barge recovery"
    noun = "改配|Recovery"
    subtitle = "保留已完成运输，按实际交接点和新时限改配。|Preserve completed legs and rebook outstanding cargo from its current terminal."
    model = RiverRecovery
    write = c.DISPATCH
    states = a.STATES
    select = (
        *c.VERIFIERS,
        "order__operator",
        "previous",
        "replacement",
        "hop__run",
        "hop__first",
        "terminal",
    )
    search = (
        "number",
        "reference",
        "order__number",
        "order__booking",
        "release_ref",
        "new_ref",
        "custody",
    )
    filters = {
        "customer": ("order__customer_id", "order__operator_id"),
        "shipment": "order__shipment_id",
        "order": "order_id",
        "terminal": "terminal_id",
        "run": "hop__run_id",
    }
    columns = [
        "编号|Report",
        "委托|Order",
        "类别|Reason",
        "原航次|Failed voyage",
        "接管点|Custody",
        "就绪|Ready",
        "时限|Deadline",
        "状态|Status",
    ]

    def row(self, r):
        return [
            link(r, self.slug),
            c.order(r.order),
            label(a.KINDS[r.kind]),
            c.voyage(r.hop.run),
            c.terminal(r.terminal),
            stamp(r.ready),
            stamp(r.deadline),
            state(r.state, a.STATES),
        ]

    def display(self, r):
        return page(
            group(
                "未完成业务|Outstanding work",
                [
                    ("原委托|Order", c.order(r.order)),
                    ("类别|Reason", label(a.KINDS[r.kind])),
                    ("原计划|Old plan", r.previous.number),
                    ("原航次|Original voyage", c.voyage(r.hop.run)),
                    ("访问号|Visit", r.hop.first.visit),
                    ("报告|Notice", r.reference),
                    ("发生|Actual", stamp(r.at)),
                    ("接管码头|Terminal", c.terminal(r.terminal)),
                    ("保管|Custody", r.custody),
                    ("办理指示|Instructions", r.authority),
                    ("撤回确认|Release", r.release_ref),
                    ("获准时间|Released", stamp(r.released)),
                    ("接续就绪|Available", stamp(r.ready)),
                    ("到达时限|Deadline", stamp(r.deadline)),
                    ("转驳上限|Transfers", r.transfers),
                    ("接续计划|New plan", r.replacement.number if r.replacement_id else ""),
                    ("新确认|New authority", r.new_ref),
                    ("新受理依据|Replacement evidence", r.booking_evidence),
                    ("接续时间|Rebooked", stamp(r.booked)),
                ],
            ),
            table(
                "时限调整|Deadline history",
                [
                    "指示|Reference",
                    "发生|Date",
                    "调整前|Previous",
                    "调整后|New",
                    "复核|Reviewer",
                    "依据|Evidence",
                ],
                [
                    [x[k] for k in ("reference", "at", "before", "deadline", "actor", "evidence")]
                    for x in r.extensions
                ],
            )
            if r.extensions
            else None,
            Reviewable.audit(self, r),
            extra=dict(
                state=r.state,
                terminal=r.terminal_id,
                previous=r.previous_id,
                replacement=r.replacement_id,
            ),
        )

    @command(
        "review",
        "核实撤回与接管|Verify release and custody",
        [
            *c.REVIEW_INPUT,
            instant("at", "撤回回执时间|Release acknowledged", False),
            code("reference", "承运撤回凭证|Release reference", 100, False),
        ],
        when=c.pending,
        roles=LEADS,
        style="primary",
    )
    def review(self, r, d):
        a.review(self, r, d)

    @command(
        "extend",
        "核准接续延期|Extend deadline",
        [*c.RECEIPT, instant("deadline", "新到达时限|New deadline")],
        when=c.accepted,
        roles=LEADS,
    )
    def extend(self, r, d):
        a.extend(self, r, d)

    @command(
        "routes",
        "比较接续航次|Compare replacements",
        CONDITIONS,
        preview=True,
        style="ai",
        when=c.accepted,
    )
    def routes(self, r, d):
        return routes.preview(self, r.order, d, rescue=r)

    @command(
        "resume",
        "确认接续|Rebook",
        [
            *CONDITIONS,
            text("snapshot", "配载版本|Plan", 64, readonly=True),
            c.AT,
            code("reference", "新承运凭证|Replacement confirmation", 100),
            proof(),
        ],
        when=c.accepted,
    )
    def resume(self, r, d):
        a.resume(self, r, d)

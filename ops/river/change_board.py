# SPDX-FileCopyrightText: 2026 yangbobo2021
from dataclasses import replace

from ..access import LEADS
from ..boards.base import command, group, label, link, page, register, stamp, state, table
from ..boards.forms import choice, code, count, instant, lines, proof, text
from ..controls.registers import CODES, Reviewable
from . import changes as a
from . import common as c
from . import solver
from .models import RiverChange
from .move_board import Operations

PLAN = [
    instant("notified", "收到变更通知|Notified at"),
    instant("earliest", "最早靠泊或延长至|Earliest arrival or extended finish"),
    instant("latest", "全程最晚完成|Latest finish"),
    choice("policy", "优先目标|Goal", solver.POLICIES, default="finish"),
]


def log(r):
    if not r.changes.exists():
        return None
    return table(
        "改泊记录|Call changes",
        [
            "编号|Change",
            "收到通知|Notified",
            "变更依据|Authority",
            "受影响风险|Risks",
            "状态|State",
        ],
        [
            [link(x, a.BOARD), stamp(x.notified), x.reference, len(x.risks), state(x.state, CODES)]
            for x in r.changes.order_by("-pk")
        ],
    )


def possible(r):
    return r.state in ("booked", "moving") and not a.pending(r)


class Rescheduling(Operations):
    @command(
        "shift",
        "重算晚靠与改泊|Review delay and berth change",
        PLAN,
        style="ai",
        when=possible,
        preview=True,
        roles=c.DISPATCH,
        help="保留站序及访问号。已靠泊时填写本次作业延长后的结束时间。|Keeps sequence and visit IDs. While alongside enter the extended finish for the current call.",
    )
    def shift(self, r, d):
        return a.preview(self, r, d)

    @command(
        "propose_shift",
        "提请改泊|Request change",
        [
            *(replace(f, readonly=True) for f in PLAN),
            text("snapshot", "测算版本|Plan digest", 64, readonly=True),
            code("reference", "变更通知编号|Change notice", 100),
            proof(),
        ],
        roles=c.DISPATCH,
        when=possible,
    )
    def propose_shift(self, r, d):
        return a.submit(self, r, d)


@register
class Approvals(c.RiverBoard):
    slug = a.BOARD
    title = "驳运改泊|Barge call changes"
    noun = "变更|Change"
    subtitle = "核实后续挂靠的码头回执和转船风险。|Check revised berth assignments and connections against terminal replies."
    model = RiverChange
    states = CODES
    select = (*c.VERIFIERS, "run")
    columns = [
        "编号|Change",
        "航次|Voyage",
        "通知|Notice",
        "最早|Earliest",
        "时限|Due",
        "风险|Risks",
        "状态|State",
    ]
    filters = {"customer": "run__formation__operator_id", "run": "run_id"}
    search = ("number", "reference", "run__voyage", "run__number")

    def row(self, r):
        return [
            link(r, self.slug),
            c.voyage(r.run),
            r.reference,
            stamp(r.earliest),
            stamp(r.latest),
            len(r.risks),
            state(r.state, CODES),
        ]

    def display(self, r):
        refs = {x["seq"]: x for x in r.confirmations}
        return page(
            group(
                "通知与处理|Notice",
                [
                    ("航次|Voyage", c.voyage(r.run)),
                    ("编号|Notice", r.reference),
                    ("接报|Received", stamp(r.notified)),
                    ("回复|Acknowledged", stamp(r.accepted)),
                ],
            ),
            table(
                "受影响站次|Remaining visits",
                [
                    "站序|Call",
                    "码头|Terminal",
                    "访问号|Visit",
                    "旧泊位|Old berth",
                    "旧开始|Old start",
                    "旧结束|Old end",
                    "新泊位|New berth",
                    "新开始|New start",
                    "新结束|New end",
                    "回执|Receipt",
                ],
                [
                    [
                        x["seq"],
                        x["terminal"],
                        x["visit"],
                        x["berth"],
                        stamp(x["start"]),
                        stamp(x["end"]),
                        y["berth"],
                        stamp(y["start"]),
                        stamp(y["end"]),
                        refs.get(x["seq"], {}).get("reference", ""),
                    ]
                    for x, y in zip(r.before, r.after, strict=True)
                ],
            ),
            table(
                "受影响委托|Affected orders",
                ["委托|Order", "风险|Risk"],
                [[ref, label(a.RISKS[k])] for ref, k in r.risks],
            ),
            Reviewable.audit(self, r),
            extra=dict(state=r.state, after=r.after, risks=r.risks, confirmations=r.confirmations),
        )

    @command(
        "review",
        "核实改泊|Review change",
        [
            *c.REVIEW_INPUT,
            instant("at", "回执时间|Receipt time", False),
            lines(
                "confirmations",
                "变更站次回执|Changed visit replies",
                [
                    count("seq", "站序|Call", 1, 24),
                    code("visit", "原访问号|Original visit", 100),
                    c.REF,
                ],
                lo=0,
                hi=24,
            ),
        ],
        when=c.pending,
        roles=LEADS,
        style="primary",
        help="批准时填写已变化站次的回执，退回时留空。|Supply responses for changed visits on approval. Leave blank for rejection.",
    )
    def review(self, r, d):
        a.review(self, r, d)

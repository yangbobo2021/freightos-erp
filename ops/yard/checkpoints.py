# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Gate actions use the same visit and version as dispatch changes."""

from ..access import LEADS
from ..boards.base import command, group, label, stamp, state, table
from ..boards.forms import choice, code, instant, proof, text
from ..boards.freight import amount_text as num
from ..boards.freight import qty
from . import common as c
from . import demand as a
from . import field as f
from . import weigh
from .models import YardSpan, YardTicket, YardUse

RECEIPT = [
    instant("at", "实际时间|Actual time"),
    code("reference", "现场或客户凭证|Receipt reference", 100),
    proof(),
]
POSITION = [code("position", "现场位置代码|Actual position", 40), *RECEIPT]
CHECK = [
    text("appointment", "客户预约号|Booking reference", 100),
    code("driver", "核对司机作业编号|Driver reference", 60),
    code("plate", "核对动力车牌|Plate", 60),
    code("trailer", "核对挂车或底盘|Trailer", 60, False),
    code("box", "核对箱号|Container", 11, False),
    *RECEIPT,
]


def active(r):
    return r.state in a.INSIDE


class Checkpoints(c.FieldBoard):
    def visible(self, r):
        actions = super().visible(r)
        if not r or not active(r):
            return actions
        x = f.current(r)
        omit = set()
        if not x:
            omit.add("finish")
        else:
            omit.update({"stage", "refuse"})
            if x.span_id:
                omit.add("begin")
        if not f.scales(x):
            omit.update({"ticket", "assess"})
        else:
            latest = x.tickets.order_by("-pk").first()
            if not latest or latest.state != "review":
                omit.add("assess")
            if not latest or latest.state not in ("clear", "accepted"):
                omit.add("finish")
        return [op for op in actions if op["code"] not in omit]

    @command(
        "arrive",
        "核验报到|Check in",
        CHECK,
        roles=c.FIELD,
        when=lambda r: r.state in a.OPEN,
        style="primary",
    )
    def arrive(self, r, d):
        f.identify(self, r, d)

    @command(
        "refuse",
        "拒绝入场|Refuse entry",
        RECEIPT,
        roles=c.FIELD,
        when=lambda r: r.state in f.SCANNING,
    )
    def refuse(self, r, d):
        f.refuse(self, r, d)

    @command(
        "follow",
        "登记拒入处理|Resolve refusal",
        RECEIPT,
        roles=c.PLAN,
        when=lambda r: r.state == "refused" and not r.events.filter(kind="follow").exists(),
    )
    def follow(self, r, d):
        f.follow(self, r, d)

    @command(
        "begin",
        "开始下一步|Begin next step",
        POSITION,
        roles=c.FIELD,
        when=active,
        style="primary",
        help="核对下方实占与预约。仓管或主管可凭依据使用兼容的替代位置。|Verify current and planned positions. Supervisors and warehouse staff may substitute compatible facilities.",
    )
    def begin(self, r, d):
        f.start(self, r, d)

    @command(
        "stage",
        "安排待位|Stage vehicle",
        POSITION,
        roles=c.FIELD,
        when=lambda r: r.state == "inside",
    )
    def stage(self, r, d):
        f.start(self, r, d, True)

    @command(
        "finish",
        "结束本次占用|Finish current step",
        POSITION,
        roles=c.FIELD,
        when=active,
        style="primary",
        help="结束出闸步骤将确认车辆离场。|Completing exit confirms departure.",
    )
    def finish(self, r, d):
        f.finish(self, r, d)

    @command(
        "ticket",
        "登记磅单|Record weight",
        [qty("gross", "实称总重 kg|Measured gross kg"), *RECEIPT],
        roles=c.FIELD,
        when=active,
        style="primary",
        help="现场凭证填写磅单号。复磅时使用新磅单，系统保留历次读数。|Use the actual ticket number. Reweigh with a new ticket. All readings remain on file.",
    )
    def ticket(self, r, d):
        weigh.read(self, r, d)

    @command(
        "assess",
        "复核磅差|Review variance",
        [
            code("ticket", "待复核磅单号|Ticket", 100),
            choice("decision", "结论|Decision", weigh.DECISIONS),
            *RECEIPT,
        ],
        roles=LEADS,
        when=active,
    )
    def assess(self, r, d):
        weigh.review(self, r, d)


def queue(q):
    visits = list(q.filter(state__in=a.INSIDE).order_by("start", "arrived", "pk")[:60])
    if not visits:
        return None
    live = {
        x.visit_id: x
        for x in YardUse.objects.filter(visit__in=visits, completed=None).select_related(
            "point", "span"
        )
    }
    pending = {}
    for s in (
        YardSpan.objects.filter(plan__visit__in=visits, plan__state="current", began=None)
        .select_related("point", "plan")
        .order_by("sequence")
    ):
        pending.setdefault(s.plan.visit_id, s)

    def row(r):
        x = live.get(r.pk)
        s = pending.get(r.pk)
        return [
            c.visit(r),
            r.plate,
            stamp(r.arrived),
            label(f.PHASES[x.span.phase if x.span_id else "hold"]) if x else label("等待|Waiting"),
            c.point(x.point) if x else "",
            stamp(x.began if x else r.last_at),
            label(f.PHASES[s.phase]) if s else "",
            c.point(s.point) if s else "",
            stamp(s.start) if s else "",
        ]

    return table(
        "现场队列 · 按预约及到达先后|On site · by appointment and arrival",
        [
            "预约|Visit",
            "车牌|Vehicle",
            "报到|Checked in",
            "环节|Phase",
            "实占|At",
            "起始|Since",
            "下一步|Next",
            "预约位置|Planned",
            "预约时刻|Scheduled",
        ],
        map(row, visits),
    )


def actual(r):
    if not r.arrived:
        return []
    uses = list(r.uses.select_related("point", "span__point", "opened", "closed").order_by("pk"))
    next_step = f.phase(r) if active(r) else None
    live = next((x for x in uses if not x.completed), None)
    return [
        group(
            "现场进展|On site",
            [
                ("报到|Checked in", stamp(r.arrived)),
                ("入场|Admitted", stamp(r.entered)),
                ("离场|Departed", stamp(r.departed)),
                ("当前实占|Current use", c.point(live.point) if live else ""),
                ("当前步骤|Open step", label(f.PHASES[next_step.phase]) if next_step else ""),
                ("预约位置|Reserved position", c.point(next_step.point) if next_step else ""),
                ("报到至入场 min|Admission min", f.minutes(r.arrived, r.entered)),
                ("实际服务 min|Service min", r.measured),
                ("在场 min|Time inside min", f.minutes(r.entered, r.departed)),
            ],
        ),
        table(
            "现场占用|Physical occupancy",
            [
                "步骤|Step",
                "预订|Planned",
                "实占|Actual",
                "开始|Begin",
                "结束|Finish",
                "分钟|Min",
                "起始凭据|Opening",
                "结束凭据|Closing",
            ],
            [
                [
                    label(f.PHASES[x.span.phase if x.span_id else "hold"]),
                    c.point(x.span.point) if x.span_id else "",
                    c.point(x.point),
                    stamp(x.began),
                    stamp(x.completed),
                    f.minutes(x.began, x.completed),
                    x.opened.reference,
                    x.closed.reference if x.closed_id else "",
                ]
                for x in uses
            ],
        ),
    ]


def readings(r):
    if not r.arrived or (r.weighing == "none" and r.service != "weigh"):
        return None
    tickets = (
        YardTicket.objects.filter(use__visit=r)
        .select_related("use__point", "event", "decision")
        .order_by("-pk")
    )
    return table(
        "现场磅单 · 最新在前|Weigh tickets · newest first",
        [
            "地磅|Scale",
            "磅单|Ticket",
            "时间|Time",
            "总重 kg|Gross kg",
            "差重 kg|Net kg",
            "偏差 kg|Variance kg",
            "状态|Status",
            "原因|Reason",
            "复核凭证|Review",
        ],
        [
            [
                c.point(t.use.point),
                t.reference,
                stamp(t.event.at),
                num(t.gross),
                num(t.net),
                num(t.variance),
                state(t.state, weigh.STATUS),
                label(t.reason) if t.reason else "",
                t.decision.reference if t.decision_id else "",
            ]
            for t in tickets
        ],
    )


def movement(p):
    uses = p.uses.select_related("visit", "span").order_by("-began")[:80]
    return table(
        "车辆实占|Vehicle history",
        ["预约|Visit", "车牌|Vehicle", "步骤|Phase", "开始|Since", "结束|Until"],
        [
            [
                c.visit(x.visit),
                x.visit.plate,
                label(f.PHASES[x.span.phase if x.span_id else "hold"]),
                stamp(x.began),
                stamp(x.completed),
            ]
            for x in uses
        ],
    )

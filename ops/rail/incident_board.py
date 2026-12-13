# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db.models import Q

from ..access import LEADS
from ..boards.base import command, group, label, link, page, register, stamp, state, table
from ..boards.forms import Lookup, area, choice, count, instant, lines, ref, text
from ..planning import SNAPSHOT
from . import common as c
from . import interruptions as failure
from . import relief
from . import timetable as t
from .models import RailIssue, TrainWagon
from .path_board import TRAINS
from .reception_board import CountActions

SLOT = Lookup(
    TrainWagon,
    ("wagon__number", "wagon__serial"),
    lambda s: f"{s.wagon.serial} · {s.position}",
    lambda q, req, r: (
        t.bookings(
            q.filter(train=r, first__seq__lte=r.current, last__seq__gt=r.current, state__in=t.LIVE)
        )
        if r
        else q.none()
    ),
)
EXPECTED = instant("expected", "预计恢复或可接续时间|Expected resumption or ready for transfer")
TIMING = [EXPECTED, *c.TRACE]
REASON = [
    text("place", "实际位置|Reported location", 180),
    area("circumstances", "原因与保管情况|Cause and custody", 500, True),
    *TIMING,
]


def reportable(r):
    return r.state in ("running", "present")


def pending(r):
    return r.state == "open"


def waiting(r):
    return pending(r) and r.kind in failure.ISOLATE


class IncidentActions(CountActions):
    @command(
        "interrupt",
        "通报晚点或滞留|Report delay or hold",
        [choice("kind", "情况|Impact", {k: failure.KINDS[k] for k in ("delay", "hold")}), *REASON],
        when=reportable,
        roles=c.DISPATCH,
    )
    def interrupt(self, r, d):
        return failure.report(self, r, dict(d, slots=[]))

    @command(
        "isolate",
        "登记分离或误接|Set aside or mark missed",
        [
            choice("kind", "情况|Impact", {k: failure.KINDS[k] for k in failure.ISOLATE}),
            lines("slots", "受影响车辆|Affected wagons", [ref("slot", "车皮|Wagon", SLOT)], hi=200),
            *REASON,
        ],
        when=lambda r: r.state == "present" and r.current < r.calls.count(),
        roles=c.DISPATCH,
        help="按承运人回执登记，涉及同一段委托的车辆须一并选择。|Record actual carrier reports. Include all wagons of each affected booking leg.",
    )
    def isolate(self, r, d):
        return failure.report(self, r, d)

    @command(
        "reverse",
        "登记始发退回|Return freight and wagons",
        [
            count("wagons", "实际退编车辆数|Wagons returned", 0, 9999),
            count("orders", "实际卸回委托数|Orders unloaded", 0),
            *c.TRACE,
        ],
        when=lambda r: r.state == "present" and r.current == 1,
        roles=LEADS,
        style="danger",
        help="只处理实际发生的整列始发退回。原计划和运单仍保留。|Record an actual reversal at origin. Allocations and notes remain in force.",
    )
    def reverse(self, r, d):
        failure.return_origin(self, r, d)


def references(train=None, order=None):
    items = (
        RailIssue.objects.filter(Q(train=train) | Q(alternative=train))
        if train
        else RailIssue.objects.filter(affected_hops__hop__plan__order=order)
    )
    return table(
        "铁路异常与改配|Interruptions and changes",
        [
            "记录|Issue",
            "原车次|Original",
            "通报|Reported",
            "情况|Kind",
            "地点|Place",
            "预计恢复|Expected",
            "改配|Relief",
            "状态|State",
        ],
        [
            [
                link(v, failure.SLUG),
                c.train(v.train),
                stamp(v.at),
                label(failure.KINDS[v.kind]),
                v.place,
                stamp(v.expected),
                c.train(v.alternative) if v.alternative_id else "",
                state(v.state, failure.STATES),
            ]
            for v in items.select_related("train", "alternative").distinct().order_by("-pk")
        ],
    )


def impact(r):
    last = r.updates.order_by("-pk").first()
    rows = (last.analysis if last else r.analysis).get("bookings", [])
    return table(
        "影响估计 · 按预计恢复时刻顺延|Impact · shift by projected delay",
        [
            "委托|Order",
            "顺延抵站|Shifted arrival",
            "后班|Onward",
            "交接期限|Due by",
            "余量 分|Slack min",
        ],
        [
            [
                link(v.hop.plan.order, c.BOOKINGS),
                stamp(row["projected"]),
                row["next"],
                stamp(row["target"]),
                row["buffer"],
            ]
            for row, v in zip(
                rows, r.affected_hops.select_related("hop__plan__order").order_by("pk"), strict=True
            )
        ],
    )


@register
class Issues(c.RailBoard):
    model = RailIssue
    slug = failure.SLUG
    title = "铁路异常与改配|Rail interruptions"
    noun = "通报|Issue"
    subtitle = "核实滞留与分离，按原交接约定复查替代班列。|Track delays and separation, compare recovery services against original commitments."
    states = failure.STATES
    select = ("train", "call__station", "alternative", "author__user", "reviewer__user")
    search = (
        "number",
        "reference",
        "train__service",
        "alternative__service",
        "affected_slots__slot__wagon__serial",
        "affected_hops__hop__plan__order__number",
        "place",
    )
    filters = {
        "train": ("train_id", "alternative_id"),
        "shipment": "affected_hops__hop__plan__order__shipment_id",
        "container": "affected_hops__hop__loads__lot__box_id",
        "station": "call__station_id",
        "wagon": "affected_slots__slot__wagon_id",
    }
    columns = [
        "记录|Issue",
        "原车次|Train",
        "情况|Event",
        "实际地点|Location",
        "通报|Reported",
        "预计恢复|Expected",
        "接续|Relief",
        "状态|State",
    ]
    write = c.DISPATCH

    def row(self, r):
        return [
            link(r, self.slug),
            c.train(r.train),
            label(failure.KINDS[r.kind]),
            r.place,
            stamp(r.at),
            stamp(r.expected),
            c.train(r.alternative) if r.alternative_id else "",
            state(r.state, self.states),
        ]

    def display(self, r):
        plan = r.resolution.get("plan")
        return page(
            group(
                "承运通报|Carrier report",
                [
                    ("事件|Event", label(failure.KINDS[r.kind])),
                    ("原车次|Service", c.train(r.train)),
                    ("所处或上次发出站|Current or last station", c.station(r.call.station)),
                    ("地点|Location", r.place),
                    ("通报时间|Report", stamp(r.at)),
                    ("通报号|Ref", r.reference),
                    ("责任方|Party", r.counterparty),
                    ("原因与保管|Circumstances", r.circumstances),
                    ("初次预计|First estimate", stamp(r.analysis.get("expected"))),
                    ("预计恢复|Current estimate", stamp(r.expected)),
                ],
            ),
            table(
                "分离与接续|Wagon custody",
                [
                    "车号|Wagon",
                    "原车序|Old position",
                    "原计划交还|Original release",
                    "新车序|Replacement position",
                    "原车位状态|Original status",
                ],
                [
                    [
                        c.wagon(x.slot.wagon),
                        x.slot.position,
                        c.station(x.last.station),
                        x.replacement.position if x.replacement_id else "",
                        state(x.slot.state, t.SLOTS),
                    ]
                    for x in r.affected_slots.select_related(
                        "slot__wagon", "last__station", "replacement"
                    ).order_by("slot__position")
                ],
            ),
            impact(r),
            table(
                "通报更新|Updates",
                [
                    "时间|Reported",
                    "预计恢复|Expected",
                    "凭证|Reference",
                    "对方|Party",
                    "经办|By",
                    "依据|Evidence",
                ],
                [
                    [
                        stamp(x.at),
                        stamp(x.expected),
                        x.reference,
                        x.counterparty,
                        x.actor.user.username,
                        x.evidence,
                    ]
                    for x in r.updates.select_related("actor__user").order_by("-pk")
                ],
            ),
            group(
                "处置|Resolution",
                [
                    ("核准时间|Confirmed at", stamp(r.resolved_at)),
                    ("接续班列|Relief", c.train(r.alternative) if r.alternative_id else ""),
                    ("回执|Receipt", r.resolution.get("reference")),
                    ("交接方|Party", r.resolution.get("counterparty")),
                    ("运单与改配依据|Contract addendum", r.resolution.get("authority")),
                ],
            )
            if r.resolved_at
            else None,
            relief.risk_table(plan["projection"]) if plan else None,
            c.decisions(r),
            extra=dict(state=r.state, alternative=r.alternative_id, impact=r.analysis, plan=plan),
        )

    @command("update", "更新恢复预计|Revise estimate", TIMING, when=pending)
    def update(self, r, d):
        failure.update(self, r, d)

    @command(
        "clear",
        "核实恢复|Confirm resumption",
        c.TRACE,
        roles=LEADS,
        when=lambda r: pending(r) and not waiting(r),
        style="primary",
    )
    def clear(self, r, d):
        failure.finish(self, r, d)

    @command(
        "alternatives",
        "比较接续班列|Compare relief trains",
        [ref("train", "限定替代班列|Pin service", TRAINS, False)],
        when=waiting,
        style="ai",
        preview=True,
    )
    def alternatives(self, r, d):
        return relief.preview(self, r, d)

    @command(
        "reassign",
        "确认改配|Confirm relief",
        [
            SNAPSHOT,
            text(
                "authority",
                "承运改配、运单及期限确认依据|Contract amendment and timing authority",
                300,
            ),
            *c.TRACE,
        ],
        when=waiting,
        roles=LEADS,
    )
    def reassign(self, r, d):
        relief.reassign(self, r, d)

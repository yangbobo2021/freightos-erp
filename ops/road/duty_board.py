# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db.models import Q
from django.utils import timezone

from ..access import LEADS
from ..boards.base import command, group, label, link, note, page, register, stamp, state, table
from ..boards.forms import Lookup, choice, count, flag, instant, proof, ref, scan, text
from ..boards.freight import CATEGORIES, qty
from ..boards.freight import amount_text as num
from ..models import Role
from . import common as c
from . import roster as s
from . import shifts as a
from .maintenance import KM
from .models import RoadShift, ShiftRule

OPERATORS = (*c.DISPATCH, Role.DRIVER)
RULE = ref(
    "rule",
    "车队工时规则|Fleet hours policy",
    Lookup(
        ShiftRule,
        ("fleet__code", "number", "reference", "fleet__name"),
        lambda x: f"{x.fleet.code} · {x.reference} · {x.end}",
        lambda q, req, obj: q.filter(state="active", fleet__state="active").select_related("fleet"),
    ),
)
OFFER = [
    RULE,
    ref("driver", "主驾|Lead driver", c.DRIVER),
    ref("partner", "搭班司机|Relief driver", c.DRIVER, False),
    ref("power", "动力车辆|Powered vehicle", c.vehicles(*c.POWER)),
    ref("trailer", "被牵引设备|Trailer or chassis", c.vehicles(*c.TOW), False),
    *c.interval(),
    qty("km", "预计行驶 km|Planned km"),
    count("drive", "预计驾驶分钟|Planned driving minutes", 1, 2880),
    c.areas(),
    c.goods(),
    proof("外部工时、休息和派车依据|Outside work, rest and planning evidence"),
]
AT = instant("at", "实际时间|Actual time")
ON = choice("person", "驾驶人|Driving", s.PERSON, required=False)


def inspection(r):
    for idx, x in enumerate(r.units):
        for i, item in enumerate(r.rule.checks):
            yield f"check_{idx}_{i}", x.registration, item


def my_team(board, r):
    member = board.req.member
    if member.role != Role.DRIVER:
        return [key for key in a.team(r) if not getattr(r, key).account_id]
    return [k for k in a.team(r) if getattr(r, k).account_id == member.pk]


def info(r, limited):
    return group(
        "当班安排|Assignment",
        [
            ("车队|Fleet", r.fleet.name if limited else c.site(r.fleet)),
            ("主驾|Lead", r.driver.name if limited else c.name(r.driver)),
            (
                "搭班|Relief",
                (r.partner.name if limited else c.name(r.partner)) if r.partner_id else "",
            ),
            ("动力车辆|Vehicle", r.power.registration if limited else c.plate(r.power)),
            (
                "挂具|Trailer",
                (r.trailer.registration if limited else c.plate(r.trailer)) if r.trailer_id else "",
            ),
            ("计划开始|Start", stamp(r.start)),
            ("计划结束|End", stamp(r.end)),
            ("实际出车|Actual start", stamp(r.began)),
            ("实际收车|Actual finish", stamp(r.ended)),
            ("计划驾驶分钟|Planned driving min", r.drive),
            ("计划里程 km|Planned km", num(r.km)),
            ("期初里程|Opening km", num(r.opening)),
            ("期末里程|Closing km", num(r.closing)),
            ("地域|Coverage", ", ".join(r.countries)),
            ("车队时区|Fleet time", r.fleet.zone),
            ("规则|Policy", r.rule.reference if limited else link(r.rule, s.RULES, "reference")),
            ("连续驾驶上限（分钟）|Max continuous min", r.rule.continuous),
            ("完整休息（分钟）|Full break min", r.rule.pause),
            ("单班驾驶上限（分钟）|Shift driving limit min", r.rule.drive),
            ("状态|Activity", label(s.ACTIVITY[r.activity]) if r.activity else ""),
            ("驾驶人|At the wheel", label(s.PERSON[r.person]) if r.person else ""),
        ],
    )


def timeline(r, limited):
    return table(
        "班次实绩|Duty events",
        ["动作|Activity", "实绩时间|Actual", "岗位|Position", "登记|Recorded", "依据|Evidence"],
        [
            [
                label(s.EVENTS[x.kind]),
                stamp(x.at),
                label(s.PERSON[x.person]) if x.person else "",
                stamp(x.created_at),
                "" if limited and x.actor_id not in (r.assigned_id, r.relief_id) else x.evidence,
            ]
            for x in r.events.all()
        ],
    )


@register
class Duties(c.RoadBoard):
    slug = s.SHIFTS
    title = "司机班次|Driver duties"
    subtitle = "核实班组、车辆、出车检查与实际工作时间。|Confirm crew, equipment, pre-trip checks and actual working time."
    noun = "班次|Duty"
    states = s.STATES
    model = RoadShift
    read = (*c.INSPECT, Role.DRIVER)
    columns = [
        "班次|Duty",
        "司机|Drivers",
        "车辆|Vehicle",
        "开始|Start",
        "结束|End",
        "异常|Issues",
        "状态|State",
    ]
    search = (
        "number",
        "power__registration",
        "trailer__registration",
        "driver__name",
        "partner__name",
        "fleet__code",
    )
    filters = {
        "driver": ("driver_id", "partner_id"),
        "asset": ("power_id", "trailer_id"),
        "fleet": "fleet_id",
    }
    select = (
        "power",
        "trailer",
        "driver__account",
        "partner__account",
        "fleet__partner",
        "rule",
        "author__user",
    )
    prefetch = ("events",)
    order = ("-flagged", "-start", "-pk")

    def query(self):
        q = super().query()
        if self.req.member.role == Role.DRIVER:
            member = self.req.member
            return q.filter(
                Q(assigned=member, driver__account=member)
                | Q(relief=member, partner__account=member)
            )
        return q

    def visible(self, r):
        cmds = super().visible(r)
        if r is None:
            return cmds
        accepted = a.accepted(r)
        member = self.req.member
        if not any(
            k not in accepted
            and (
                getattr(r, k).account_id == member.pk
                if member.role == Role.DRIVER
                else not getattr(r, k).account_id
            )
            for k in a.team(r)
        ):
            cmds = [x for x in cmds if x["code"] != "accept"]
        if member.role in c.DISPATCH and any(
            x.account_id and x.account.active and x.account.role == Role.DRIVER for x in r.crew
        ):
            hidden = {"begin", "finish"}
            if all(x.account_id for x in r.crew):
                hidden.add("activity")
            cmds = [x for x in cmds if x["code"] not in hidden]
        return cmds

    def row(self, r):
        return [
            link(r, self.slug),
            " · ".join(x.name for x in r.crew),
            " · ".join(x.registration for x in r.units),
            stamp(r.start),
            stamp(r.end),
            label("待核实|Review", "blocked") if r.flagged else "",
            state(r.state, self.states),
        ]

    def display(self, r):
        limited = self.req.member.role == Role.DRIVER
        sections = [
            info(r, limited),
            table(
                "可承运|Cargo scope", ["货类|Cargo"], [[label(CATEGORIES[x])] for x in r.categories]
            ),
        ]
        if not limited:
            sections.extend(
                [
                    group(
                        "派班核对|Assignment checks",
                        [
                            ("调度|Dispatcher", r.author.user.username),
                            (
                                "原始证明编号|Authority references",
                                ", ".join(r.snapshot["documents"]),
                            ),
                            ("依据|Evidence", r.evidence),
                            ("原因|Reason", r.reason),
                            ("异常处理|Exception review", r.review),
                        ],
                    ),
                    table(
                        "排班时的滚动时间窗|Rolling window at scheduling",
                        [
                            "人员|Driver",
                            "天|Days",
                            "累计班长（分钟）|Duty min",
                            "累计驾驶（分钟）|Drive min",
                            "涉及记录|Prior records",
                        ],
                        [
                            [k, x["days"], x["duty"], x["driving"], ", ".join(x["sources"])]
                            for k, x in r.snapshot["crew"].items()
                        ],
                    ),
                ]
            )
        when = r.ended or timezone.now()
        stats = s.elapsed(r, when) if r.began else {}
        accepted = a.accepted(r)
        notes = []
        if r.flagged:
            notes = [
                note("班次异常，需主管核实。|Supervisor review needed.", "warning"),
                *[note(a.ISSUES[k], "warning") for k in a.alerts(r)],
            ]
        if r.state == "active":
            notes.extend(
                note(a.ISSUES[x], "warning")
                for x in s.limits(r, when, stats)
                if x not in a.alerts(r)
            )
        from . import dispatch, plans, routing

        trips = r.runs.order_by("start")
        if limited:
            trips = trips.filter(state__in=dispatch.KNOWN)
        sections.append(
            table(
                "当班运次|Trips",
                ["运次|Run", "出发|Start", "收车|End", "状态|State"],
                [
                    [
                        link(x, plans.RUNS),
                        stamp(x.start),
                        stamp(x.end),
                        state(x.state, routing.RUN_STATES),
                    ]
                    for x in trips
                ],
            )
        )
        sections.append(timeline(r, limited))
        if r.began:
            begin = next(x for x in r.events.all() if x.kind == "begin")
            sections.append(
                table(
                    "现场核对|Pre-trip checks",
                    ["设备|Unit", "事项|Check", "已核实|Verified"],
                    [[x["registration"], x["item"], x["passed"]] for x in begin.details["checks"]],
                )
            )
        return page(
            *sections,
            notes=notes,
            metrics=[
                ("已确认|Accepted", f"{len(accepted)} / {len(r.crew)}"),
                ("主驾分钟|Lead min", stats.get("driven", 0)),
                ("搭班分钟|Relief min", stats.get("shared", 0)),
                ("休息分钟|Break min", stats.get("paused", 0)),
                ("最长连续驾驶|Peak driving min", stats.get("peak", 0)),
            ],
            extra=dict(
                state=r.state,
                flagged=r.flagged,
                elapsed=stats,
                accepted=sorted(accepted),
                activity=r.activity,
            ),
        )

    @command("new", "安排班次|Plan shift", OFFER, create=True, style="primary")
    def new(self, r, d):
        return a.offered(self, r, d)

    def consent_fields(self, r):
        keys = [k for k in my_team(self, r) if k not in a.accepted(r)]
        return [
            choice(
                "person",
                "身份|Position",
                {k: s.PERSON[k] for k in keys},
                default=keys[0] if len(keys) == 1 else None,
            ),
            choice(
                "decision", "答复|Decision", {"accept": "确认|Accept", "decline": "退回|Decline"}
            ),
            AT,
            proof("工时、休息与接班确认|Hours, rest and confirmation"),
        ]

    @command(
        "accept",
        "确认或退回|Accept or decline",
        "consent_fields",
        roles=OPERATORS,
        when=lambda r: r.state == "pending",
        style="primary",
    )
    def confirm(self, r, d):
        a.decide(self, r, d)

    def inspect_fields(self, r):
        return [
            AT,
            scan("power", "实车注册号|Actual vehicle", 60),
            *([scan("trailer", "挂具注册号|Actual trailer", 60)] if r.trailer_id else []),
            KM,
            *[flag(key, [reg + " · " + item] * 2) for key, reg, item in inspection(r)],
            proof("逐车核对记录|Vehicle checks"),
        ]

    @command(
        "begin",
        "出车检查|Pre-trip check",
        "inspect_fields",
        roles=OPERATORS,
        when=lambda r: r.state == "ready" and not r.flagged,
        style="primary",
    )
    def start(self, r, d):
        d["checks"] = [
            dict(registration=reg, item=item, passed=d.pop(k)) for k, reg, item in inspection(r)
        ]
        d.setdefault("trailer", "")
        a.start(self, r, d)

    @command(
        "defect",
        "上报设备问题|Report defect",
        [
            choice("asset", "设备|Unit", {"power": "动力车|Vehicle", "trailer": "挂具|Trailer"}),
            AT,
            text("topic", "异常情况|Issue", 240),
            text("responsible", "处理单位|Assigned to", 140),
            proof(),
        ],
        roles=OPERATORS,
        when=lambda r: r.state in s.BOOKED,
        style="danger",
    )
    def issue(self, r, d):
        a.defect(self, r, d)

    @command(
        "activity",
        "登记作业变化|Record activity",
        [choice("activity", "进入状态|New status", s.ACTIVITY), ON, AT, proof()],
        roles=OPERATORS,
        when=lambda r: r.state == "active",
        style="primary",
        help="在确保安全时记录。严禁在驾驶中操作。|Record only when safe. Do not use while driving.",
    )
    def activity(self, r, d):
        a.update(self, r, d)

    @command(
        "finish",
        "收车登记|End shift",
        [
            AT,
            KM,
            choice("fuel", "能源|Energy", c.ENERGY, required=False),
            qty("energy", "用量|Quantity", required=False),
            proof(),
        ],
        roles=OPERATORS,
        when=lambda r: r.state == "active",
    )
    def finish(self, r, d):
        a.finish(self, r, d)

    @command(
        "review",
        "核实异常|Review issue",
        [proof("异常、外部工时与后续安排|Resolution, hours and rescheduling")],
        roles=LEADS,
        when=lambda r: r.flagged,
    )
    def review(self, r, d):
        a.review(self, r, d)

    @command(
        "cancel",
        "取消排班|Cancel duty",
        [proof()],
        when=lambda r: r.state in s.OPEN,
        style="danger",
    )
    def cancel(self, r, d):
        a.cancel(self, r, d)

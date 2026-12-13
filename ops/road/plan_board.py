# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Expose the optimizer's decision and the underlying stop schedule to dispatch."""

from dataclasses import replace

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
from ..boards.forms import Lookup, choice, flag, instant, lines, number, proof, ref, text
from ..boards.freight import amount_text as num
from ..money import formatted
from . import cartage, matrix, path, places, plans, roster, routing
from . import common as c
from .models import RoadOrder, RoadPlan, RoadShift
from .solver import FOCI, Solution

SHIFT_JOIN = ("power", "trailer", "driver__account", "partner__account", "fleet__partner", "rule")
DUTY = Lookup(
    RoadShift,
    ("number", "power__registration", "driver__name", "fleet__code"),
    lambda x: f"{x.number} · {x.driver.name} · {x.power.registration}",
    lambda q, req, obj: q.filter(state__in=roster.BOOKED).select_related(*SHIFT_JOIN),
)
OPEN = Lookup(
    RoadOrder,
    (
        "number",
        "reference",
        "loading__code",
        "unloading__code",
        "customer__name",
        "batch__reference",
    ),
    lambda x: f"{x.number} · {x.reference} · {x.loading.code} → {x.unloading.code}",
    lambda q, req, obj: q.filter(state="open").select_related(*cartage.JOINS),
)
INPUT = [
    ref("matrix", "已核准路段与币种|Approved matrix and currency", matrix.SELECT),
    choice("focus", "优先目标|Priority", FOCI, default="cost"),
    flag("history", "按已完成运次预留时间|Adjust for past trips", default=True),
    lines(
        "orders",
        "待排委托|Orders",
        [
            ref("order", "提送委托|Order", OPEN),
            ref("pinned", "限定班次|Restrict to duty", DUTY, False),
        ],
        hi=24,
    ),
    lines(
        "teams",
        "候选车组与内部成本|Candidates and internal costs",
        [
            ref("shift", "司机班次|Duty", DUTY),
            ref("origin", "可用位置|Available at", places.LOCATIONS),
            ref("destination", "收车地点|End point", places.LOCATIONS),
            instant(
                "depart",
                "出发时间|Depart at",
                False,
                hint="留空按不早于班次开始的下一个五分钟刻度计算。|Blank uses next five-minute mark or duty start, if later.",
            ),
            number("fixed", "出车固定费用|Fixed cost", "0", "10000000", default="0"),
            number("per_km", "每公里成本|Cost per km", "0", "100000"),
            number("hourly", "每小时成本|Cost per hour", "0", "100000", default="0"),
        ],
        hi=8,
        hint="按路段版本币种填成本假设，用于决策试算。|Enter planning assumptions in the matrix currency.",
    ),
]
HIDDEN = [replace(f, readonly=True) for f in INPUT]
HELP = "优先覆盖高优先级委托，再比较成本、空驶或余量。保留未分配委托，不直接派发。|Prioritise high-priority orders, then compare cost, empty distance or slack. Unassigned orders remain open."


def gaps(data):
    records = []
    if data["skipped"]:
        records.append(
            table(
                "未分配委托|Unassigned orders",
                ["委托|Order", "委托号|Reference", "限制或取舍|Reason"],
                [[x["number"], x["reference"], x["reason"]] for x in data["skipped"]],
            )
        )
    if data["excluded"]:
        records.append(
            table(
                "不可用班次|Unavailable duties",
                ["班次|Duty", "原因|Reason"],
                list(data["excluded"].items()),
            )
        )
    return records


def sample(n):
    return str(n) if n >= routing.MIN_SAMPLE else f"{n} / {routing.MIN_SAMPLE}"


def timing(h):
    return str(h) + " min"


def preview_sections(work, sol, data):
    yield group(
        "方案表现|Performance",
        [
            ("运次|Trips", data["fleet"]),
            ("安排委托|Assigned", data["count"]),
            ("总里程 km|Distance km", data["km"]),
            ("空驶 km|Empty km", data["empty"]),
            ("最小时间余量|Smallest buffer", timing(data["slack"])),
            ("总工时|Total time", timing(data["minutes"])),
            ("路段依据|Road data", work.matrix.reference),
            ("可行候选评估|Feasible tours evaluated", work.complete),
        ],
    )
    yield from gaps(data)
    for v, t in sol.trips:
        s = v.s
        title = f"{s.number} · {s.driver.name} · {s.power.registration}"
        yield group(
            [title, title],
            [
                ("出发|Depart", places.at(v.origin, v.start) + " · " + v.origin.code),
                ("收车|Finish", places.at(v.destination, t.at) + " · " + v.destination.code),
                (
                    "峰值 / 可用载重 kg|Peak / available payload kg",
                    num(t.peak) + " / " + num(v.capacity),
                ),
                ("驾驶|Driving", timing(t.drive)),
                ("预留休息|Break allowance", timing(t.pause)),
                ("等候|Waiting", timing(t.waiting)),
                ("总里程 km|Distance km", num(t.km)),
                ("空驶 km|Empty km", num(t.empty)),
                ("含通行费|Tolls included", num(t.toll)),
                (
                    "运次成本|Run cost",
                    v.matrix.currency + " " + formatted(t.cost, v.matrix.currency),
                ),
            ],
        )
        yield path.preview(v, t)
        yield table(
            "作业次序|Stop sequence",
            [
                "作业|Task",
                "场所|Site",
                "委托号|Reference",
                "km",
                "行前休息 min|Break before min",
                "到达（当地）|ETA (local)",
                "完成（当地）|Done (local)",
                "在车 kg|Loaded kg",
                "余量 min|Slack min",
                "行驶样本|Travel samples",
                "作业样本|Handling samples",
            ],
            [
                [
                    label(routing.STOPS[x.kind]),
                    x.site.code,
                    work.all[abs(x.code)].reference if x.code else "",
                    num(x.edge.km) if x.edge else "0",
                    x.pause,
                    places.at(x.site, x.arrival),
                    places.at(x.site, x.end),
                    num(x.weight),
                    x.slack,
                    sample(x.traffic) if x.edge else "",
                    sample(x.history) if x.code else "",
                ]
                for x in t.stops
            ],
        )


def preview(board, d, replacing=None):
    work, query, candidates = plans.choices(board, d, replacing)
    if replacing:
        query.pop("orders")
        if candidates and candidates[0][2]["skipped"]:
            return suggestions(
                "",
                [
                    option(
                        "未完全覆盖，暂不能改派|Incomplete replacement",
                        "请核对未覆盖的委托。|Review unassigned orders.",
                        {},
                        gaps(candidates[0][2]),
                    )
                ],
                HELP,
            )
    notes = []
    if work.clip:
        notes.append(
            note(
                "已限制搜索宽度，结果可能还有改进空间。|Search was bounded. Additional feasible routes may exist.",
                "warning",
            )
        )
    if d["history"]:
        notes.append(
            note(
                "同路段车型或同场所作业及货类达到 5 次实绩时采用第 80 百分位，保留原计划下限。样本不足按原值。|At 5 observations use the 80th percentile by leg and vehicle or site, task and cargo. Never shorten original allowances."
            )
        )
    if not candidates:
        data = dict(skipped=work.problems(Solution()), excluded=work.reasons)
        return suggestions(
            "",
            [
                option(
                    "没有找到可执行组合|No feasible match found",
                    "核对限制或增加候选班次。|Review constraints or add another crew.",
                    {},
                    gaps(data),
                )
            ],
            HELP,
            notes,
        )
    options = []
    for solution, _, data, snapshot in candidates:
        currency = work.matrix.currency
        amount = currency + " " + formatted(solution.cost, currency)
        n = len(work.all)
        yes = data["count"]
        size = data["fleet"]
        empty = data["empty"]
        slack = data["slack"]
        options.append(
            option(
                [
                    f"安排 {yes}/{n} 票 · {size} 个运次 · {amount}",
                    f"{yes}/{n} orders · {size} runs · {amount}",
                ],
                [
                    f"空驶 {empty} km，最小余量 {slack} 分钟",
                    f"{empty} km empty, {slack} min buffer",
                ],
                {**query, "snapshot": snapshot},
                list(preview_sections(work, solution, data)),
                FOCI[data["selected"]],
            )
        )
    return suggestions("reassign" if replacing else "reserve", options, HELP, notes)


def itinerary(run):
    return table(
        [run.number + " · 站序", run.number + " · Stops"],
        [
            "序号|Stop",
            "作业|Task",
            "场所|Site",
            "委托|Order",
            "预计到达|ETA",
            "预计结束|ETD",
            "km",
            "在车 kg|Loaded kg",
            "驾驶 min|Drive min",
            "休息 min|Break min",
            "托位|Pallets",
            "m³",
        ],
        [
            [
                x.sequence,
                label(routing.STOPS[x.kind]),
                places.addr(x.place),
                link(x.order, cartage.ORDERS, hint=x.order.reference) if x.order_id else "",
                stamp(x.arrival),
                stamp(x.end),
                num(x.km),
                num(x.weight),
                x.drive,
                x.pause,
                x.pallets,
                num(x.volume),
            ]
            for x in run.stops.select_related("place", "order").order_by("sequence")
        ],
    )


@register
class Plans(c.RoadBoard):
    model = RoadPlan
    slug = plans.PLANS
    title = "智能配车|Route planning"
    subtitle = "比较多车多站提送方案，核对容量、余量和每段依据。|Compare multi-stop vehicle assignments and review capacity, buffers and evidence."
    noun = "配车计划|Route plan"
    states = plans.STATES
    select = ("matrix", "actor__user")
    search = (
        "number",
        "matrix__reference",
        "runs__number",
        "runs__shift__number",
        "runs__shift__power__registration",
        "runs__stops__order__reference",
    )
    filters = {"shift": "runs__shift_id", "order": "runs__stops__order_id", "matrix": "matrix_id"}
    columns = [
        "计划|Plan",
        "目标|Goal",
        "运次|Runs",
        "委托|Orders",
        "空驶 km|Empty km",
        "成本|Cost",
        "经办人|Planner",
        "状态|State",
    ]

    def row(self, r):
        d = r.summary
        return [
            link(r, self.slug),
            label(FOCI[r.focus]),
            d["fleet"],
            d["count"],
            d["empty"],
            r.matrix.currency + " " + d["cost"],
            r.actor.user.username,
            state(r.state, self.states),
        ]

    def display(self, r):
        d = r.summary
        trips = list(
            r.runs.select_related(
                "shift__driver", "shift__power", "origin", "destination"
            ).order_by("pk")
        )
        notes = []
        if r.reason:
            notes.append(note([r.reason, r.reason], "warning"))
        if d["clipped"]:
            notes.append(note("已限制搜索宽度。|Bounded search."))
        return page(
            group(
                "配车依据|Decision",
                [
                    ("路段|Matrix", link(r.matrix, matrix.MATRICES, "reference")),
                    ("所选目标|Selected objective", label(FOCI[r.focus])),
                    (
                        "运次成本|Trip cost",
                        r.matrix.currency + " " + formatted(d["cost"], r.matrix.currency),
                    ),
                    ("候选数|Feasible tours", d["candidates"]),
                    ("经办人|Dispatcher", r.actor.user.username),
                    ("核准依据|Evidence", r.evidence),
                    ("计划摘要|Decision digest", r.snapshot),
                ],
            ),
            table(
                "出车安排|Trips",
                [
                    "运次|Run",
                    "班次|Duty",
                    "司机|Driver",
                    "车辆|Vehicle",
                    "出发|Start",
                    "结束|End",
                    "行驶 km|Distance km",
                    "空驶 km|Empty km",
                    "成本|Cost",
                    "状态|State",
                ],
                [
                    [
                        link(x, plans.RUNS),
                        link(x.shift, roster.SHIFTS),
                        c.name(x.shift.driver),
                        c.plate(x.shift.power),
                        stamp(x.start),
                        stamp(x.end),
                        num(x.km),
                        num(x.empty),
                        formatted(x.cost, x.currency),
                        state(x.state, routing.RUN_STATES),
                    ]
                    for x in trips
                ],
            ),
            *gaps(d),
            *[section for x in trips for section in [path.overview(x), itinerary(x)]],
            table(
                "候选比较|Comparisons",
                [
                    "侧重|Objective",
                    "安排委托|Assigned",
                    "成本|Cost",
                    "空驶 km|Deadhead km",
                    "余量 min|Slack min",
                ],
                [
                    [label(FOCI[x["focus"]]), x["count"], x["cost"], x["empty"], x["slack"]]
                    for x in d["alternatives"]
                ],
            ),
            metrics=[
                ("已安排|Assigned", d["count"]),
                ("总里程 km|Distance km", d["km"]),
                ("空驶 km|Empty km", d["empty"]),
                ("时间余量 min|Slack min", d["slack"]),
            ],
            notes=notes,
            extra=dict(state=r.state, count=d["count"], runs=[x.pk for x in trips]),
        )

    @command(
        "solve",
        "比较配车方案|Compare routes",
        INPUT,
        create=True,
        preview=True,
        style="ai",
        help=HELP,
    )
    def solve(self, r, d):
        return preview(self, d)

    @command(
        "reserve",
        "确认并预留|Reserve routes",
        [
            *HIDDEN,
            text("snapshot", "核对标识|Digest", 64, readonly=True),
            flag("partial", "确认保留未分配的委托（如有）|Keep any unmatched orders open"),
            proof(
                "已核对路线、休息地点、起始位置和成本依据|Route, break sites, start position and cost review"
            ),
        ],
        create=True,
        style="hidden",
    )
    def reserve(self, r, d):
        return plans.install(self, d)

    @command(
        "withdraw",
        "撤回预留|Withdraw plan",
        [proof("撤回依据|Withdrawal evidence")],
        style="danger",
        when=lambda r: r.state in ("reserved", "warning"),
    )
    def withdraw(self, r, d):
        plans.withdraw(self, r, d)

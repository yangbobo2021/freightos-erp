# SPDX-FileCopyrightText: 2026 yangbobo2021
from dataclasses import replace

from ..access import LEADS
from ..boards.base import command, group, label, link, note, page, register, stamp, state, table
from ..boards.forms import choice, code, count, instant, proof, ref, text
from ..boards.freight import amount_text as num
from ..controls.registers import CODES, Reviewable
from . import common as c
from . import eri_board, quays, solver
from . import rotations as rot
from .change_board import log as changes_log
from .load_board import free_space
from .models import RiverVoyage, RiverWindow
from .move_board import run_log
from .notice_batch import records
from .notice_board import handling


@register
class Windows(c.RiverBoard):
    slug = c.SLOTS
    model = RiverWindow
    title = "驳运泊位时窗|Barge windows"
    noun = "时窗|Window"
    subtitle = "按泊位核实作业时段和码头承诺的处理能力。|Verify berth availability and agreed handling rates."
    write = c.DISPATCH
    states = CODES
    select = (*c.VERIFIERS, "terminal")
    search = ("number", "terminal__code", "terminal__name", "berth", "reference")
    filters = {"terminal": "terminal_id", "customer": "terminal__operator_id", "berth": "berth"}
    columns = [
        "时窗|Window",
        "码头|Terminal",
        "泊位|Berth",
        "当地开始|Local start",
        "当地结束|Local end",
        "箱次/h|Moves/h",
        "kg/h",
        "暂停|Held",
        "状态|State",
    ]

    def row(self, r):
        return [
            link(r, self.slug),
            c.terminal(r.terminal),
            r.berth,
            c.here(r.terminal, r.start),
            c.here(r.terminal, r.end),
            r.moves_hour,
            r.kg_hour,
            r.held,
            state(r.state, CODES),
        ]

    def display(self, r):
        return page(
            group(
                "时段与能力|Window and throughput",
                [
                    ("码头|Terminal", c.terminal(r.terminal)),
                    ("泊位|Berth", r.berth),
                    ("当地开始|Local start", c.here(r.terminal, r.start)),
                    ("当地结束|Local end", c.here(r.terminal, r.end)),
                    ("准备 min|Setup min", r.setup),
                    ("箱次/h|Moves/h", r.moves_hour),
                    ("其他货 kg/h|Other kg/h", r.kg_hour),
                    ("依据|Reference", r.reference),
                    ("暂停|Held", r.held),
                ],
            ),
            table(
                "占用与历史|Occupancy and history",
                [
                    "航次|Voyage",
                    "修订|Revision",
                    "站序|Call",
                    "开始|Start",
                    "结束|Finish",
                    "箱次|Moves",
                    "非箱 kg|Other kg",
                    "占用|Held",
                    "状态|State",
                ],
                [
                    [
                        c.voyage(x.run),
                        x.revision,
                        x.seq,
                        c.here(r.terminal, x.start),
                        c.here(r.terminal, x.end),
                        x.moves,
                        num(x.loose),
                        x.held,
                        state(x.state, rot.CALLS),
                    ]
                    for x in r.calls.select_related("run").order_by("-held", "-start")[:150]
                ],
            ),
            Reviewable.audit(self, r),
            extra=dict(state=r.state, held=r.held, bookings=r.calls.filter(held=True).count()),
        )

    @command(
        "new",
        "登记泊位时窗|Add window",
        [
            ref("terminal", "码头|Terminal", c.TERMINAL),
            code("berth", "泊位|Berth", 70),
            instant("start", "开放|Opens"),
            instant("end", "关闭|Closes"),
            count("setup", "每次准备分钟|Setup min", 0, 1440),
            count("moves_hour", "每小时装卸箱次|Container moves per hour", 0, 10000, default=0),
            count("kg_hour", "非箱货每小时 kg|Other kg per hour", 0, 100000000, default=0),
            code("reference", "码头依据编号|Terminal reference", 100),
            proof(),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        return quays.open_window(self, d)

    @command(
        "review",
        "核实窗口|Review window",
        c.REVIEW_INPUT,
        when=c.pending,
        roles=LEADS,
        style="primary",
    )
    def review(self, r, d):
        quays.review(self, r, d)

    @command(
        "pause",
        "暂停时窗|Pause window",
        [proof()],
        when=lambda r: c.accepted(r) and not r.held,
        style="danger",
    )
    def pause(self, r, d):
        quays.pause(self, r, d)

    @command(
        "resume",
        "恢复时窗|Resume window",
        [proof()],
        when=lambda r: c.accepted(r) and r.held,
        roles=LEADS,
    )
    def resume(self, r, d):
        quays.pause(self, r, d)

    @command(
        "withdraw",
        "撤销时窗|Withdraw window",
        [proof()],
        when=c.accepted,
        roles=LEADS,
        style="danger",
    )
    def withdraw(self, r, d):
        quays.remove(r, d)


SNAP = [
    text("snapshot", "排程依据|Plan ticket", 40000, readonly=True),
    proof("计划与承运方依据|Planning authority"),
]
SEQ = count("seq", "挂靠站序|Call number", 1, 24)
VISIT = code("visit", "码头访问号|Terminal visit ID", 100, False)


def visits(title, items):
    return table(
        title,
        [
            "版次|Rev",
            "站序|Call",
            "码头|Terminal",
            "泊位|Berth",
            "当地开始|Local start",
            "当地结束|Local end",
            "航行 min|Sail min",
            "等待 min|Wait min",
            "箱次|Moves",
            "非箱 kg|Other kg",
            "访问号|Visit ID",
            "状态|State",
        ],
        [
            [
                x.revision,
                x.seq,
                c.terminal(x.terminal),
                link(x.window, c.SLOTS, "berth", x.window.number),
                c.here(x.terminal, x.start),
                c.here(x.terminal, x.end),
                x.sail,
                x.idle,
                x.moves,
                num(x.loose),
                x.visit,
                state(x.state, rot.CALLS),
            ]
            for x in items
        ],
    )


@register
class Voyages(eri_board.Reporting):
    slug = c.RUNS
    model = RiverVoyage
    title = "驳运联合排程|Barge rotations"
    subtitle = "比较多站挂靠、避免船驳和泊位冲突，再逐站核对受理。|Compare calls across free berth and vessel slots, then check terminal replies."
    noun = "航次|Voyage"
    write = c.DISPATCH
    states = rot.STATES
    select = ("formation__operator", "author__user")
    search = ("number", "formation__name", "voyage", "reference", "formation__reference")
    filters = {
        "formation": "formation_id",
        "customer": "formation__operator_id",
        "craft": "formation__members__vessel_id",
        "terminal": "calls__terminal_id",
        "visit": "calls__visit",
    }
    columns = [
        "航次|Voyage",
        "船组|Formation",
        "承运方|Carrier",
        "开始|Start",
        "完成|Finish",
        "预约|Request",
        "版次|Revision",
        "状态|State",
    ]

    def row(self, r):
        return [
            c.voyage(r),
            c.formation(r.formation),
            r.formation.operator.name,
            stamp(r.start),
            stamp(r.end),
            r.reference,
            r.revision,
            state(r.state, rot.STATES),
        ]

    def display(self, r):
        calls = list(rot.current(r))
        previous = (
            r.calls.exclude(revision=r.revision)
            .select_related("window", "terminal")
            .order_by("-revision", "seq")[:150]
        )
        notes = []
        if any(x.held and x.window.held for x in calls):
            notes.append(
                note(
                    "所选泊位暂停，请重新核对。|A window is on hold. Check the booking.", "warning"
                )
            )
        if r.formation.members.filter(vessel__held=True).exists():
            notes.append(
                note("本航次包含已暂停船舶。|A member of this formation is on hold.", "warning")
            )
        return page(
            group(
                "预约条件|Rotation",
                [
                    ("航次号|Voyage no.", r.voyage),
                    ("船组|Formation", c.formation(r.formation)),
                    ("版本|Revision", r.revision),
                    ("目标|Goal", label(solver.POLICIES[r.plan["policy"]])),
                    ("额外缓冲 min|Buffer min", r.plan["buffer"]),
                    ("最晚完成|Finish by", stamp(r.latest)),
                    ("制定人|Planner", r.author.user.username),
                    ("排程依据|Authority", r.evidence),
                    ("预约时间|Request time", stamp(r.requested)),
                    ("预约号|Request", r.reference),
                ],
            ),
            changes_log(r),
            eri_board.log(self, r),
            *run_log(r),
            visits("本次挂靠|Current calls", calls),
            table(
                "业务记录|Rotation log",
                [
                    "版本|Rev",
                    "站序|Call",
                    "操作|Action",
                    "实绩|When",
                    "参考号|Reference",
                    "经办人|Operator",
                    "凭据|Evidence",
                ],
                [
                    [
                        x.revision,
                        x.call.seq if x.call_id else "",
                        label(rot.ACTIONS[x.kind]),
                        stamp(x.at),
                        x.reference,
                        x.actor.user.username,
                        x.evidence,
                    ]
                    for x in r.logs.select_related("call", "actor__user").order_by("-pk")[:200]
                ],
            ),
            *free_space(r, calls),
            handling(records(r)) if records(r).exists() else None,
            visits("历史挂靠|Prior calls", previous) if r.revision > 1 else None,
            metrics=[
                ("挂靠|Calls", len(calls)),
                ("站间等待 min|Waiting min", sum(x.idle for x in calls)),
                ("完工余量 min|Deadline margin min", int((r.latest - r.end).total_seconds() // 60)),
            ],
            notes=notes,
            extra=dict(
                state=r.state,
                revision=r.revision,
                calls=[
                    dict(
                        id=x.pk,
                        seq=x.seq,
                        terminal=x.terminal_id,
                        window=x.window_id,
                        start=x.start,
                        end=x.end,
                        state=x.state,
                        idle=x.idle,
                        visit=x.visit,
                        held=x.held,
                        arrived=x.arrived,
                        departed=x.departed,
                    )
                    for x in calls
                ],
            ),
        )

    @command(
        "plan", "优化挂靠|Optimise calls", solver.INTENT, create=True, style="ai", preview=True
    )
    def plan(self, r, d):
        return solver.preview(self, r, d)

    @command("new", "预留航次|Reserve voyage", SNAP, create=True, style="primary")
    def new(self, r, d):
        return rot.plan(self, r, d)

    @command(
        "request",
        "登记预约已送|Record request",
        c.RECEIPT,
        when=lambda r: r.state == "planned",
        style="primary",
        help="登记已经送达的外部预约依据。|Record an external request that has already been made.",
    )
    def request(self, r, d):
        rot.request(self, r, d)

    @command(
        "reply",
        "登记码头回复|Record terminal reply",
        [
            SEQ,
            choice("response", "答复|Response", rot.RESPONSES),
            VISIT,
            instant("start", "确认开始|Confirmed start", False),
            instant("end", "确认结束|Confirmed end", False),
            *c.RECEIPT,
        ],
        when=lambda r: r.state == "requested",
        style="primary",
        help="受理时填访问号与确认时段，拒绝时留空。|Supply visit ID and matching times for acceptance. Leave these blank for rejection.",
    )
    def reply(self, r, d):
        rot.respond(self, r, d)

    @command(
        "recall",
        "登记撤约申请|Record recall",
        c.RECEIPT,
        when=lambda r: r.state in ("requested", "booked"),
        style="danger",
    )
    def recall(self, r, d):
        rot.recall(self, r, d)

    @command(
        "cancel",
        "逐站撤销回执|Record cancellation",
        [SEQ, VISIT, *c.RECEIPT],
        when=lambda r: r.state == "recall",
        style="primary",
    )
    def cancel(self, r, d):
        rot.cancel(self, r, d)

    def original(self, r):
        return [replace(f, default=r.plan[f.key]) for f in solver.INTENT]

    @command(
        "replan",
        "重排挂靠|Replan calls",
        "original",
        when=lambda r: r.state == "released",
        style="ai",
        preview=True,
    )
    def replan(self, r, d):
        return solver.preview(self, r, d)

    @command("amend", "确认改约|Apply new rotation", SNAP, when=lambda r: r.state == "released")
    def amend(self, r, d):
        rot.plan(self, r, d)

    @command(
        "void",
        "注销航次|Void voyage",
        [proof()],
        when=lambda r: r.state in ("planned", "released"),
        style="danger",
    )
    def void(self, r, d):
        rot.void(self, r, d)

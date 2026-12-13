# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Route details and per-trip dispatch controls."""

from django.db.models import Q

from ..access import revise
from ..boards.base import command, link, page, register, stamp, state
from ..boards.forms import choice, count, instant, proof, scan, text
from ..boards.freight import amount_text as num
from . import common as c
from . import dispatch as a
from . import places, plan_board, plans, proofs, recovery, roster, routing, trip_sheet
from .maintenance import KM
from .models import RoadRun
from .plan_board import SHIFT_JOIN

OPERATORS = (*c.DISPATCH, c.Role.DRIVER)
AT = instant("at", "实际时间|Actual time")
SITE = scan("site", "场所代码|Site code", 40)
DRIVING = choice(
    "person", "驾驶人（换驾时指定）|Driver for next leg", roster.PERSON, required=False
)
ELIGIBLE = ("planned", "offered", "accepted")
CHANGE = [x for x in plan_board.INPUT if x.key != "orders"]
CARRY = [x for x in plan_board.HIDDEN if x.key != "orders"]
OPS = {"respond", "begin", "arrive", "work", "handover", "leave", "report", "interrupt"}


def onsite(r, expected):
    choices = [expected, "diverted"] if expected == "handled" else [expected]
    return r.state == "active" and r.stops.filter(sequence=r.current, state__in=choices).exists()


def stop_fields(r):
    return [count("sequence", "当前站序|Current stop", 1, 1000, default=r.current), AT, SITE]


@register
class Runs(c.RoadBoard):
    model = RoadRun
    read = (*c.INSPECT, c.Role.DRIVER)
    slug = plans.RUNS
    title = "运次调度|Trip dispatch"
    subtitle = "按班次、车牌、司机、站点或委托追踪实际作业。|Follow trips by duty, vehicle, driver, site or order."
    noun = "运次|Trip"
    states = routing.RUN_STATES
    select = ("origin", "destination", "plan__matrix", *(f"shift__{x}" for x in SHIFT_JOIN))
    search = (
        "number",
        "plan__number",
        "shift__driver__name",
        "shift__power__registration",
        "shift__number",
        "stops__order__reference",
        "stops__order__number",
        "stops__place__code",
        "stops__place__name",
    )
    filters = {
        "plan": "plan_id",
        "shift": "shift_id",
        "driver": ("shift__driver_id", "shift__partner_id"),
        "site": "stops__place_id",
        "order": "stops__order_id",
        "shipment": "stops__order__shipment_id",
        "container": "stops__order__container_id",
        "customer": "stops__order__customer_id",
    }
    order = ("-start", "-pk")
    columns = [
        "运次|Trip",
        "班组|Duty",
        "实际车辆|Vehicle",
        "司机|Driver",
        "出发|Start",
        "终点|Finish",
        "预计里程 km|Planned km",
        "状态|State",
    ]

    def query(self):
        q = super().query()
        member = self.req.member
        if member.role == c.Role.DRIVER:
            return q.filter(
                Q(shift__assigned=member, shift__driver__account=member)
                | Q(shift__relief=member, shift__partner__account=member),
                state__in=a.KNOWN,
            )
        return q

    def visible(self, r):
        cmds = super().visible(r)
        if r and not a.operator(self, r.shift):
            return [x for x in cmds if x["code"] not in OPS]
        return cmds

    def overview(self, q):
        if self.req.member.role == c.Role.DRIVER:
            return page()
        return trip_sheet.dashboard(q)

    def row(self, r):
        limited = self.req.member.role == c.Role.DRIVER
        return [
            link(r, self.slug),
            link(r.shift, roster.SHIFTS),
            r.shift.power.registration if limited else c.plate(r.shift.power),
            r.shift.driver.name if limited else c.name(r.shift.driver),
            stamp(r.start),
            r.destination.code if limited else places.addr(r.destination),
            num(r.km),
            state(r.state, self.states),
        ]

    def display(self, r):
        return trip_sheet.display(self, r)

    @command(
        "offer",
        "派发运次|Dispatch trip",
        [AT, proof("派发和路线核准依据|Release and route review")],
        when=lambda r: r.state == "planned",
        style="primary",
    )
    def offer(self, r, d):
        a.offer(self, r, d)

    @command(
        "swap",
        "比较改派|Compare replacements",
        CHANGE,
        preview=True,
        style="ai",
        when=lambda r: r.state in ELIGIBLE,
        help="原运次尚未出发时可改派，所有委托须有新安排。|All orders must be assigned before the original trip can be released.",
    )
    def swap(self, r, d):
        return plan_board.preview(self, d, r)

    @command(
        "reassign",
        "确认改派|Reassign",
        [
            *CARRY,
            text("snapshot", "依据摘要|Digest", 64, readonly=True),
            proof("改派依据|Reassignment evidence"),
        ],
        style="hidden",
        when=lambda r: r.state in ELIGIBLE,
    )
    def reassign(self, r, d):
        replacement = plans.install(self, {**d, "partial": False}, r)
        a.track(self, r, "reassign", d, replacement=replacement.number)
        return plans.PLANS, replacement

    @command(
        "respond",
        "接受或退回运次|Accept or decline trip",
        [
            choice(
                "decision", "答复|Response", {"accept": "确认|Accept", "decline": "退回|Decline"}
            ),
            AT,
            proof("接单或退回依据|Acceptance or reason for decline"),
        ],
        roles=OPERATORS,
        style="primary",
        when=lambda r: r.state == "offered",
    )
    def respond(self, r, d):
        a.respond(self, r, d)

    @command(
        "begin",
        "运次出发|Start trip",
        [AT, SITE, scan("plate", "实际车牌|Vehicle plate", 60), KM, DRIVING, proof()],
        roles=OPERATORS,
        style="primary",
        when=lambda r: r.state == "accepted",
    )
    def begin(self, r, d):
        a.begin(self, r, d)

    def arrival_fields(self, r):
        return [*stop_fields(r), KM, proof("现场到达依据|Arrival evidence")]

    @command(
        "arrive",
        "登记到场|Arrive",
        "arrival_fields",
        roles=OPERATORS,
        style="primary",
        when=lambda r: onsite(r, "planned"),
    )
    def arrive(self, r, d):
        a.arrive(self, r, d)

    def work_fields(self, r):
        return [*stop_fields(r), proof()]

    @command(
        "work",
        "开始交接|Begin handling",
        "work_fields",
        roles=OPERATORS,
        style="primary",
        when=lambda r: onsite(r, "arrived"),
    )
    def work(self, r, d):
        a.start(self, r, d)

    def proof_fields(self, r):
        return [
            *stop_fields(r),
            scan("order", "委托编号|Order number", 40),
            count("pieces", "本次交接件数|Pieces this handover"),
            scan("reference", "交接回执号|Receipt reference", 120),
            text("witness", "现场交接人|Counterparty", 120),
            proof("实交依据|Handover evidence"),
            *proofs.CAPTURE,
        ]

    @command(
        "handover",
        "确认交接批次|Record handover",
        "proof_fields",
        roles=OPERATORS,
        style="primary",
        when=lambda r: onsite(r, "handling"),
    )
    def handover(self, r, d):
        a.handover(self, r, d)

    @command(
        "interrupt",
        "登记途中停靠|Report unplanned stop",
        "arrival_fields",
        roles=OPERATORS,
        style="danger",
        when=lambda r: (
            onsite(r, "planned") and r.stops.filter(sequence=r.current, road__isnull=False).exists()
        ),
        help="仅在已实际停靠后填报调度确认的中途场所与里程。后续行程将暂停，等待重新核准。|Record the confirmed intermediate site after stopping. The remaining trip will require review.",
    )
    def interrupt(self, r, d):
        recovery.interrupt(self, r, d)

    def incident_fields(self, r):
        return [
            *stop_fields(r),
            choice("kind", "异常类别|Incident", recovery.REASONS),
            proof("现场情况、交接差额与依据|Incident, affected pieces and evidence"),
        ]

    @command(
        "report",
        "报告交接异常|Report incident",
        "incident_fields",
        roles=OPERATORS,
        style="danger",
        when=lambda r: (
            r.state == "active"
            and r.stops.filter(
                sequence=r.current, state__in=["arrived", "handling", "handled", "diverted"]
            ).exists()
        ),
    )
    def report(self, r, d):
        recovery.report(self, r, d)

    def departure_fields(self, r):
        return [*stop_fields(r), DRIVING, proof("离场依据|Departure evidence")]

    @command(
        "leave",
        "确认离场|Leave site",
        "departure_fields",
        roles=OPERATORS,
        style="primary",
        when=lambda r: onsite(r, "handled"),
    )
    def leave(self, r, d):
        a.leave(self, r, d)

    @command(
        "withdraw",
        "撤回运次|Withdraw run",
        [proof()],
        style="danger",
        when=lambda r: r.state in ELIGIBLE,
    )
    def withdraw(self, r, d):
        a.track(self, r, "withdraw", d)
        plans.release(self, r, d["evidence"])
        revise(r.shift)

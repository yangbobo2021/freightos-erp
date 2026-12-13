# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Route details and per-trip dispatch controls."""

from ..access import revise
from ..boards.base import command, group, link, page, register, stamp, state
from ..boards.forms import proof
from ..boards.freight import amount_text as num
from ..money import formatted
from . import common as c
from . import matrix, path, places, plans, roster, routing
from .models import RoadRun
from .plan_board import SHIFT_JOIN, itinerary


@register
class Runs(c.RoadBoard):
    model = RoadRun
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

    def row(self, r):
        return [
            link(r, self.slug),
            link(r.shift, roster.SHIFTS),
            c.plate(r.shift.power),
            c.name(r.shift.driver),
            stamp(r.start),
            places.addr(r.destination),
            num(r.km),
            state(r.state, self.states),
        ]

    def display(self, r):
        rate = r.snapshot["terms"]
        return page(
            group(
                "调度要求|Assignment",
                [
                    ("配车计划|Plan", link(r.plan, plans.PLANS)),
                    ("班次|Duty", link(r.shift, roster.SHIFTS)),
                    ("司机|Driver", c.name(r.shift.driver)),
                    ("车辆|Vehicle", c.plate(r.shift.power)),
                    ("出发地|Start point", places.addr(r.origin)),
                    ("收车地|End point", places.addr(r.destination)),
                    ("出发|Start", stamp(r.start)),
                    ("预计完成|Finish", stamp(r.end)),
                    ("备注|Reason", r.reason),
                ],
            ),
            path.overview(r),
            itinerary(r),
            group(
                "内部成本试算|Internal estimate",
                [
                    ("有向路段|Matrix", link(r.plan.matrix, matrix.MATRICES, "reference")),
                    ("币种|Currency", r.currency),
                    ("固定成本|Fixed", rate["fixed"]),
                    ("每公里|Per km", rate["per_km"]),
                    ("每小时|Per hour", rate["hourly"]),
                    ("通行费|Tolls", r.snapshot["toll"]),
                    ("合计|Total", formatted(r.cost, r.currency)),
                ],
            ),
            metrics=[
                ("行驶 km|Distance km", num(r.km)),
                ("空驶 km|Empty km", num(r.empty)),
                ("驾驶 min|Drive min", r.drive),
                ("预留休息 min|Break min", r.pause),
            ],
            extra=dict(state=r.state),
        )

    @command(
        "withdraw",
        "撤回运次|Withdraw run",
        [proof()],
        style="danger",
        when=lambda r: r.state == "planned",
    )
    def withdraw(self, r, d):
        plans.release(self, r, d["evidence"])
        revise(r.shift)

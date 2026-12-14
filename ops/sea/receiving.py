# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Destination tally and exception resolution. Never overwrite the original outturn."""

from django.utils import timezone

from ..access import LEADS, record_event, revise
from ..boards.base import Board, command, external, group, link, page, register, stamp, state
from ..boards.duties import request_action, resolve_action
from ..boards.forms import choice, count, instant, lines, proof, text
from ..boards.freight import ensure
from ..carriage import outturn
from .loads import HANDLERS, active, event
from .models import SeaClaim

OUTCOMES = {
    "recovered": "全部补回|Recovered",
    "claim": "索赔交接|Claim handed over",
    "adjust": "核准差异|Authorized adjustment",
}
CLAIMS = {"open": "待调查|Open", **OUTCOMES}


def record(board, unit, item, at):
    job = item.part.shipment
    task = request_action(
        board.req,
        f"/work/sea-units/{unit.pk}",
        f"outturn-{item.pk}",
        f"核对海运到货差异 · {job.number}",
        f"{unit.code} · 应到 {item.packages} / 实收 {item.received} / 破损 {item.damaged}",
        shipment=job,
        owner=job.owner,
    )
    claim = board.add(SeaClaim, "EX", item=item, at=at, task=task)
    revise(task, work_link=f"/work/sea-claims/{claim.pk}")
    record_event(
        board.req,
        claim,
        "outturn",
        unit=unit.code,
        job=job.number,
        received=item.received,
        damaged=item.damaged,
    )


def tally_fields(u):
    items = list(active(u))
    return [
        instant("at", "实际拆箱或点收时间|Unpacked at"),
        lines(
            "items",
            "逐项核对|Destination tally",
            [
                choice(
                    "row",
                    "货物|Load",
                    {
                        i.pk: f"{i.part.shipment.number} · {i.line.goods if i.line else i.part.shipment.goods} · {i.packages} pcs"
                        for i in items
                    },
                ),
                count("received", "实收件数|Received packages", 0, 2147483647),
                count("damaged", "其中破损|Damaged within received", 0, 2147483647, default=0),
                text("discharge", "点收或差异凭证|Tally or exception record", 180),
            ],
            default=[dict(row=str(i.pk), received=i.packages, damaged=0) for i in items],
            hi=max(1, len(items)),
        ),
        proof("拆箱或点收总凭证|Outturn record"),
    ]


def tally(board, u, d):
    entries = {str(x.pk): x for x in active(u)}
    for row in d["items"]:
        item = entries.pop(row["row"], None)
        ensure(item, "同一项不能重复核对。")
        ensure(row["damaged"] <= row["received"], "破损件数超过实收数量。")
        revise(item, received=row["received"], damaged=row["damaged"], discharge=row["discharge"])
        if item.damaged or item.received != item.packages:
            record(board, u, item, d["at"])
    ensure(not entries, "请逐项核对。")
    event(board, u, "stripped", d["at"], d["evidence"])
    revise(u, state="stripped")
    if u.booking.service == "loose":
        revise(u, state="returned")


@register
class Exceptions(Board):
    slug = "sea-claims"
    module = "ocean"
    title = "拆箱差异|Outturn exceptions"
    noun = "到货差异|Outturn exception"
    subtitle = "保留原始点收量、补回与索赔依据|Original counts, recoveries and claim handovers"
    states = CLAIMS
    model = SeaClaim
    write = HANDLERS
    select = ("item__part__shipment", "item__unit", "task")
    search = ("number", "item__part__shipment__number", "item__unit__code", "item__discharge")
    filters = {
        "shipment": "item__part__shipment_id",
        "unit": "item__unit_id",
        "booking": "item__unit__booking_id",
        "customer": "item__part__shipment__customer_id",
    }
    columns = (
        "差异|Exception",
        "单元|Unit",
        "单票|Job",
        "应到|Expected",
        "实收|Received",
        "破损|Damaged",
        "状态|State",
    )

    def row(self, r):
        i = r.item
        return [
            link(r, self.slug),
            link(i.unit, "sea-units", "code"),
            external(i.part.shipment, "shipments"),
            i.packages,
            i.received,
            i.damaged,
            state(r.state, CLAIMS),
        ]

    def display(self, r):
        i = r.item
        return page(
            group(
                "原始记录与处理|Original and resolution",
                [
                    ("单元|Unit", link(i.unit, "sea-units", "code")),
                    ("业务单|Shipment", external(i.part.shipment, "shipments")),
                    ("发生|Occurred", stamp(r.at)),
                    ("品名|Goods", i.line.goods if i.line_id else i.part.shipment.goods),
                    ("唛头|Marks", i.marks),
                    ("应到|Expected", i.packages),
                    ("实收|Received", i.received),
                    ("破损|Damaged", i.damaged),
                    ("点收凭证|Evidence", i.discharge),
                    ("关联任务|Task", external(r.task, "tasks")),
                    ("补回件数|Recovered", r.recovered),
                    ("结案凭据|Resolution", r.outcome),
                    ("结案|Closed", stamp(r.closed_at)),
                ],
            ),
            notes=outturn.notices(i.part.shipment),
            extra={"task": r.task_id, "state": r.state},
        )

    @command(
        "resolve",
        "核准差异处理|Resolve discrepancy",
        [
            choice("action", "处理结果|Disposition", OUTCOMES),
            count("recovered", "已补回件数|Units recovered", 0, 2147483647, default=0),
            instant("at", "处理时间|Resolved at"),
            proof("复核、补回或索赔交接凭据|Resolution or claim receipt"),
        ],
        roles=LEADS,
        when=lambda r: r.state == "open",
        style="primary",
    )
    def close(self, r, d):
        i = r.item
        ensure(r.at <= d["at"] <= timezone.now(), "请核对处理时间。")
        missing = max(0, i.packages - i.received) + i.damaged
        ensure(d["recovered"] <= missing, "补回数超过短少及破损合计。")
        if d["action"] == "recovered":
            ensure(
                i.received <= i.packages and missing == d["recovered"], "数量未完全补回或有溢收。"
            )
        revise(
            r,
            state=d["action"],
            recovered=d["recovered"],
            closed_at=d["at"],
            by=self.req.member,
            outcome=d["evidence"],
        )
        resolve_action(self.req, r.task.work_link, r.task.source, d["evidence"])
        record_event(
            self.req,
            i.part.shipment,
            "outturn_resolution",
            claim=r.number,
            recovered=d["recovered"],
            resolution=d["action"],
        )
        outturn.sync(self.req, i.part.shipment)

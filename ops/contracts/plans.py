# SPDX-FileCopyrightText: 2026 yangbobo2021
"""The original routing decision and actual capacity activity stay distinct."""

from django.db.models import Count, Q

from ..access import COMMERCIAL, SALES
from ..boards.base import (
    Board,
    external,
    group,
    label,
    link,
    note,
    page,
    register,
    stamp,
    state,
    table,
)
from ..boards.freight import amount_text as fmt
from .models import AllocationPlan
from .options import STRATEGIES
from .pools import DRAW_STATES, MEASURES


@register
class Plans(Board):
    module = "trade"
    slug = "capacity-plans"
    title = "承运分配|Carrier plans"
    noun = "分配记录|Carrier plan"
    subtitle = "合并核算采购、交期和客户配额，跟进真实占用|Choose contracts across shipments and track actual draws"
    model = AllocationPlan
    read = COMMERCIAL
    write = SALES
    select = ("actor__user",)
    search = (
        "number",
        "draws__shipment__number",
        "draws__shipment__customer_name",
        "draws__quota__pool__carrier",
        "draws__quota__number",
        "draws__number",
        "evidence",
    )
    filters = {
        "customer": "draws__shipment__customer_id",
        "shipment": "draws__shipment_id",
        "quota": "draws__quota_id",
        "pool": "draws__quota__pool_id",
    }
    columns = (
        "分配单|Plan",
        "确认时间|Confirmed",
        "偏好|Goal",
        "选中 / 申请|Planned / Requested",
        "采购估算|Est. buy",
        "预留 / 使用 / 退还|Held / Used / Released",
        "经办|By",
    )

    def query(self):
        return (
            super()
            .query()
            .defer("proposal")
            .annotate(
                **{s: Count("draws", filter=Q(draws__state=s), distinct=True) for s in DRAW_STATES}
            )
        )

    def row(self, r):
        return [
            link(r, self.slug),
            stamp(r.created_at),
            label(STRATEGIES[r.strategy]),
            f"{r.summary['count']} / {r.summary['requested']}",
            f"{r.currency} {r.summary['buy']}",
            f"{r.held} / {r.used} / {r.released}",
            r.actor.user.username,
        ]

    def display(self, r):
        entries = list(r.draws.select_related("quota__pool", "shipment").order_by("pk"))
        return page(
            group(
                "决策依据|Decision",
                [
                    ("目标|Goal", label(STRATEGIES[r.strategy])),
                    ("确认时间|Confirmed", stamp(r.created_at)),
                    ("确认人|Confirmed by", r.actor.user.username),
                    ("核对依据|Evidence", r.evidence),
                    ("分配版本|Planner", r.proposal["algorithm"]),
                    ("方案摘要|Digest", r.digest),
                ],
            ),
            table(
                "实际占用|Actual draws",
                [
                    "配额流水|Draw",
                    "业务单|Shipment",
                    "承运人|Carrier",
                    "协议|Agreement",
                    "当时预留|Planned",
                    "当前记录|Recorded",
                    "单位|Unit",
                    "计划出发|Scheduled",
                    "实际出发|Actual",
                    "状态|State",
                ],
                [
                    [
                        link(d, "draws"),
                        external(d.shipment, "shipments"),
                        d.quota.pool.carrier,
                        link(d.quota, "quotas"),
                        d.basis["amount"],
                        fmt(d.quantity),
                        label(MEASURES[d.quota.pool.measure]),
                        d.basis["departure"],
                        d.departure if d.state == "used" else "",
                        state(d.state, DRAW_STATES),
                    ]
                    for d in entries
                ],
            ),
            metrics=[
                ("本次预留|Selected", f"{r.summary['count']} / {r.summary['requested']}"),
                ("原采购估算|Est. buy", f"{r.currency} {r.summary['buy']}"),
                ("已使用|Used", r.used),
                ("已退还|Released", r.released),
            ],
            notes=[
                note(
                    "采购估算仅反映确认时的协议，退还和改配请核对各票最新占用。|Estimates reflect the original agreement. Check each shipment for releases and reassignments."
                )
            ],
            extra={"proposal": r.proposal},
        )

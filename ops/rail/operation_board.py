# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import LEADS
from ..boards.base import command, group, label, link, stamp, table
from ..boards.forms import Lookup, choice, code, count, lines, proof, ref, text
from ..boards.freight import amount_text as num
from ..boards.freight import qty
from ..models import Role
from . import clearance as gate
from . import common as c
from . import operations as ops
from . import timetable as t
from .models import RailAuthority, RailEvent, RailHop

FIELD = (*c.OFFICE, Role.WAREHOUSE)
PRESENT = gate.at_station
COUNT = [count("wagons", "核对车数|Wagons on receipt", 0, 9999), *c.TRACE]
SEALS = lines(
    "seals",
    "逐箱点交|Seals",
    [code("box", "箱号|Container", 11), text("seal", "封志|Seal", 40)],
    lo=0,
    hi=500,
)
RECEIPT = [
    count("packages", "实交件数|Actual packages", 0),
    qty("weight", "货物毛重 kg（不含箱）|Gross excluding box kg", 0),
    SEALS,
    *c.TRACE,
]


def options(q, r):
    return (
        q.filter(train=r, first__seq__lte=r.current, last__seq__gte=r.current)
        .exclude(state__in=("void", "done", "held"))
        .select_related("plan__order")
    )


def which(h):
    return f"{h.plan.order.number} · {h.plan.order.reference} · {h.plan.order.booking}"


def hop_lookup(mode):
    def query(q, req, r):
        if not r:
            return q.none()
        rows = options(q, r)
        if mode == "load":
            return rows.filter(state="planned", first__seq=r.current)
        if mode == "unload":
            return rows.filter(state="arrived", last__seq=r.current)
        return rows

    return ref(
        "hop",
        "铁路委托|Rail booking",
        Lookup(
            RailHop,
            (
                "plan__order__number",
                "plan__order__reference",
                "plan__order__booking",
                "plan__order__shipment__number",
            ),
            which,
            query,
        ),
    )


def authority_fields(keys):
    return [
        hop_lookup("control"),
        choice("kind", "手续|Control", {k: v for k, v in gate.AUTHORITY.items() if k in keys}),
        choice(
            "effect",
            "约束确认|Decision",
            gate.EFFECT if set(keys) == gate.BORDER else {"confirmed": gate.EFFECT["confirmed"]},
            default="confirmed",
        ),
        text("point", "实际办理地点|Actual control point", 160),
        *c.TRACE,
    ]


RECORDED = Lookup(
    RailAuthority,
    ("reference", "point", "hop__plan__order__number"),
    lambda x: (
        x.reference + " · " + x.hop.plan.order.number + " · " + gate.AUTHORITY[x.kind].split("|")[0]
    ),
    lambda q, req, r: (
        q.filter(call__train=r, call__seq=r.current, active=True).select_related("hop__plan__order")
        if r
        else q.none()
    ),
)


def receipt_table(events):
    return table(
        "运行与交接回执|Movement receipts",
        [
            "时间|At",
            "货站|Station",
            "事件|Event",
            "委托|Order",
            "回执|Reference",
            "交接方|Party",
            "经办人|Operator",
            "车号或件数|Wagons or pieces",
            "依据|Evidence",
        ],
        [
            [
                stamp(x.at),
                c.station(x.call.station),
                label(ops.KINDS[x.kind]),
                link(x.hop.plan.order, c.BOOKINGS) if x.hop_id else "",
                x.reference,
                x.counterparty,
                x.actor.user.username,
                x.details.get("packages", " · ".join(x.details.get("vehicles", []))),
                x.evidence,
            ]
            for x in events.select_related(
                "call__station", "actor__user", "hop__plan__order"
            ).order_by("-at", "-pk")[:300]
        ],
    )


def controls(rows):
    return table(
        "关务与承运交接|Controls and interchange",
        [
            "货站|Stop",
            "手续|Kind",
            "委托|Order",
            "实际地点|Point",
            "确认|Decision",
            "时间|At",
            "经办|Operator",
            "责任方|Party",
            "凭据|Authority",
            "依据|Evidence",
            "撤销|Withdrawn",
        ],
        [
            [
                c.station(x.call.station),
                label(gate.AUTHORITY[x.kind]),
                link(x.hop.plan.order, c.BOOKINGS),
                x.point,
                label(gate.EFFECT[x.effect]),
                stamp(x.at),
                x.actor.user.username,
                x.counterparty,
                x.reference,
                x.evidence,
                x.withdrawal.get("reason", ""),
            ]
            for x in rows.select_related(
                "actor__user", "hop__plan__order", "call__station"
            ).order_by("-pk")[:300]
        ],
    )


def work(r, stops):
    if not r.current:
        return []
    position = stops[r.current - 1]
    running = r.state == "running"
    blocks = [
        group(
            "当前进度|Progress",
            [
                (
                    "最近发站|Departed from" if running else "当前站|Station",
                    c.station(position.station),
                ),
                (
                    "下一站|Next station",
                    c.station(stops[r.current].station) if r.current < len(stops) else "",
                ),
                ("上次回执|Last report", stamp(r.last_at)),
            ],
        )
    ]
    if PRESENT(r):
        requirements = gate.pending(r)
        if requirements:
            blocks.append(
                table(
                    "待核实手续|Outstanding controls",
                    ["委托|Order", "手续|Control", "班列段|Service leg"],
                    [
                        [link(h.plan.order, c.BOOKINGS), label(gate.AUTHORITY[k]), h.seq]
                        for h, k in requirements
                    ],
                )
            )
        rows = []
        for h in gate.at(r).filter(state__in=("planned", "arrived")):
            if h.first_id != position.pk and h.last_id != position.pk:
                continue
            lots = ops.lots(h)
            rows.append(
                [
                    link(h.plan.order, c.BOOKINGS),
                    label("卸交|Unload" if h.state == "arrived" else "接装|Load"),
                    sum(x.lot.packages for x in lots),
                    num(sum(x.lot.weight for x in lots)),
                    " · ".join(x.lot.box.code for x in lots if x.lot.box_id),
                ]
            )
        if rows:
            blocks.append(
                table(
                    "本站点交|Local handling",
                    [
                        "委托|Order",
                        "待办|Action",
                        "计划件数|Packages",
                        "货物毛重 kg|Gross kg",
                        "箱号|Containers",
                    ],
                    rows,
                )
            )
    return blocks


def order_movement(r):
    if r.state not in ("planned", "moving", "arrived", "done"):
        return []
    return [
        receipt_table(RailEvent.objects.filter(hop__plan__order=r)),
        controls(RailAuthority.objects.filter(hop__plan__order=r)),
    ]


def finish(r):
    return PRESENT(r) and r.current == r.calls.count()


class Operations(c.RailBoard):
    @command("activate", "始发报到|Open at origin", c.TRACE, when=t.available, roles=c.DISPATCH)
    def activate(self, r, d):
        ops.open_service(self, r, d)

    @command(
        "couple",
        "登记编入|Attach wagons",
        COUNT,
        when=lambda r: (
            PRESENT(r) and r.slots.filter(state="planned", first__seq=r.current).exists()
        ),
        roles=c.DISPATCH,
    )
    def couple(self, r, d):
        ops.transfer(self, r, d, True)

    @command(
        "detach",
        "登记摘下|Detach wagons",
        COUNT,
        when=lambda r: PRESENT(r) and r.slots.filter(state="coupled", last__seq=r.current).exists(),
        roles=c.DISPATCH,
    )
    def detach(self, r, d):
        ops.transfer(self, r, d, False)

    @command(
        "load",
        "登记接装|Confirm load",
        [hop_lookup("load"), *RECEIPT],
        when=lambda r: PRESENT(r) and r.hops.filter(first__seq=r.current, state="planned").exists(),
        roles=FIELD,
        style="primary",
    )
    def load(self, r, d):
        ops.exchange(self, r, d)

    @command(
        "unload",
        "核对卸交|Confirm unloading",
        [hop_lookup("unload"), *RECEIPT],
        when=lambda r: PRESENT(r) and r.hops.filter(last__seq=r.current, state="arrived").exists(),
        roles=FIELD,
        style="primary",
    )
    def unload(self, r, d):
        ops.exchange(self, r, d, False)

    @command(
        "crossing",
        "登记出入境核验|Record frontier check",
        authority_fields(gate.BORDER),
        when=PRESENT,
        roles=gate.OFFICERS,
    )
    def crossing(self, r, d):
        gate.approve(self, r, d)

    @command(
        "transfer",
        "登记承运与换装|Record interchange",
        authority_fields(gate.HANDOFF),
        when=PRESENT,
        roles=c.OFFICE,
    )
    def interchange(self, r, d):
        gate.approve(self, r, d)

    @command(
        "undo_authority",
        "撤销未用凭证|Revoke unused control",
        [ref("authority", "凭证|Authority", RECORDED), c.AT, proof()],
        when=PRESENT,
        roles=LEADS,
        style="danger",
    )
    def undo_authority(self, r, d):
        gate.withdraw(self, r, d)

    @command(
        "depart",
        "登记发车|Depart train",
        COUNT,
        when=lambda r: PRESENT(r) and not finish(r),
        roles=c.DISPATCH,
    )
    def depart(self, r, d):
        ops.depart(self, r, d)

    @command(
        "arrive",
        "登记抵站|Report arrival",
        COUNT,
        when=lambda r: r.state == "running",
        roles=c.DISPATCH,
        style="primary",
    )
    def arrive(self, r, d):
        ops.arrive(self, r, d)

    @command("finish", "终到交清|Complete service", c.TRACE, when=finish, roles=c.DISPATCH)
    def finish(self, r, d):
        ops.complete(self, r, d)

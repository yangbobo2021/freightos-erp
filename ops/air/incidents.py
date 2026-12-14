# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal

from ..access import LEADS, record_event, revise
from ..boards.base import (
    command,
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
from ..boards.forms import Lookup, count, instant, proof, ref
from . import shortages
from .common import GROUND, INCIDENTS, Amount, complete, demand, task
from .models import AirBooking, AirIncident

STATES = {
    "claim": "已核准未补回|Shortfall confirmed",
    "open": "待处理|Open",
    "closed": "已结案|Resolved",
    "abandoned": "已撤销|Cancelled",
}


def report(board, hop, house, kind, pieces, evidence, at, missing=None):
    name = INCIDENTS[kind].split("|")[0]
    event = task(
        board.req,
        house.shipment,
        f"处理空运{name} · {house.label}",
        f"{hop.flight.code} · {hop.booking.number} · {name} {pieces} 件。\n{evidence}",
        f"air-incident-{hop.pk}-{house.pk}",
    )
    incident = board.add(
        AirIncident,
        "AIH",
        hop=hop,
        house=house,
        kind=kind,
        pieces=pieces,
        occurred=at,
        report=evidence,
        task=event,
        missing=missing.payload() if missing else {},
    )
    event.work_link = f"/work/air-incidents/{incident.pk}"
    event.save(update_fields=["work_link"])
    record_event(
        board.req,
        incident,
        "incident",
        house=house.label,
        flight=hop.flight.code,
        pieces=pieces,
        kind=kind,
        evidence=evidence,
    )
    return incident


def close(req, incident, at, qty, receipt, recovery=None):
    shortages.check_time(incident, at)
    new = incident.recovered + qty
    demand(0 < qty and new <= incident.pieces, "补到或核对数量超过未处理件数。")
    resolved = new == incident.pieces
    revise(
        incident,
        recovered=new,
        history=[
            *incident.history,
            {"at": at.isoformat(), "actor": req.user.username, "pieces": qty, "evidence": receipt},
        ],
        state="closed" if resolved else "open",
        resolution=receipt if resolved else "",
        recovery=recovery,
    )
    if resolved:
        complete(req, incident.task, receipt)
    revise(incident.hop.booking)
    revise(incident.house.file)


def linked_recoveries(q, req, incident):
    return q.filter(
        file=incident.house.file,
        loads__house=incident.house,
        state="arrived",
        id__gt=incident.hop.booking_id,
    ).exclude(pk=incident.hop.booking_id)


@register
class Incidents(shortages.Shortages):
    module = "air"
    slug = "air-incidents"
    title = "空运异常|Air exceptions"
    noun = "空运异常|Air exception"
    subtitle = "跟踪短装、到货差异与补运凭据|Short shipments, variances and recovery evidence"
    model = AirIncident
    write = GROUND
    states = STATES
    select = (
        "hop__booking",
        "hop__flight",
        "house__file",
        "house__shipment",
        "task__owner__user",
        "recovery",
    )
    search = ("number", "hop__booking__number", "hop__flight__code", "house__label", "task__number")
    filters = {
        "shipment": "house__shipment_id",
        "file": "house__file_id",
        "booking": "hop__booking_id",
    }
    columns = (
        "事件|Incident",
        "航班|Flight",
        "运单|House",
        "差异|Variance",
        "未处理件数|Open pieces",
        "负责人|Owner",
        "状态|State",
    )

    def row(self, r):
        return [
            link(r, self.slug),
            r.hop.flight.code,
            r.house.label,
            label(INCIDENTS[r.kind]),
            shortages.outstanding(r),
            r.task.owner.user.username if r.task.owner else "",
            state(r.state, STATES),
        ]

    def display(self, r):
        return page(
            group(
                "事件与责任|Incident",
                [
                    ("航班|Flight", link(r.hop.flight, "flights", "code")),
                    ("订舱|Booking", link(r.hop.booking, "air-bookings")),
                    ("档案|File", link(r.house.file, "air-files")),
                    ("单票|Shipment", external(r.house.shipment, "shipments")),
                    ("运单|House", r.house.label),
                    ("任务|Task", external(r.task, "tasks")),
                    ("事件时间|Event", stamp(r.occurred)),
                    ("报告|Report", r.report),
                    ("结案|Resolution", r.resolution),
                    (
                        "补运|Recovery booking",
                        link(r.recovery, "air-bookings") if r.recovery else "",
                    ),
                ],
            ),
            table(
                "逐次登记|History",
                [
                    "时间|At",
                    "经办|By",
                    "操作|Action",
                    "件数|Pieces",
                    "终局回执|Final reply",
                    "凭据|Receipt",
                ],
                [
                    [
                        stamp(e["at"]),
                        e["actor"],
                        label(
                            shortages.ACTIONS[e["action"]]
                            if "action" in e
                            else ("实际补到|Recovered" if r.kind == "short" else "核对|Reconciled")
                        ),
                        e["pieces"],
                        e.get("reply", ""),
                        e["evidence"],
                    ]
                    for e in r.history
                ],
            ),
            metrics=[
                ("异常|Issue", label(INCIDENTS[r.kind])),
                ("原件数|Reported", r.pieces),
                ("实际补到|Recovered" if r.kind == "short" else "已处理|Cleared", r.recovered),
                ("已核准未补回|Confirmed shortfall", shortages.lost(r)),
                ("未处理|Open", shortages.outstanding(r)),
            ],
            notes=[
                note(
                    "从航空档案对余量重新订舱。待补运实际到货后，关联该批次复核。|Rebook the outstanding balance from the air file and link the recovery after arrival.",
                    "warning",
                )
            ]
            if r.state == "open" and r.kind == "offload"
            else shortages.notices(r),
            extra={
                "review": shortages.pending(r),
                "unrecovered": shortages.lost(r),
                "state": r.state,
                "pieces": r.pieces,
                "recovered": r.recovered,
                "task": r.task_id,
            },
        )

    @command(
        "recover",
        "登记补到|Record recovery",
        [
            count("pieces", "本次补到件数|Recovered pieces"),
            instant("at", "实际补到|Received at"),
            proof("补到交接凭据|Recovery receipt"),
        ],
        when=lambda r: r.state == "open" and r.kind == "short" and not shortages.pending(r),
        style="primary",
    )
    def recover(self, r, d):
        close(self.req, r, d["at"], d["pieces"], d["evidence"])

    @command(
        "match",
        "关联补运到货|Match replacement",
        [
            ref(
                "booking",
                "同一分单已到货的补运批次|Reconciled booking for this house",
                Lookup(
                    AirBooking,
                    ("number", "request_ref", "confirmation"),
                    lambda r: f"{r.number} · {r.confirmation}",
                    linked_recoveries,
                ),
            ),
            instant("at", "核对时刻|Reconciled at"),
            proof("核对凭据|Receipt"),
        ],
        when=lambda r: r.state == "open" and r.kind == "offload",
        style="primary",
    )
    def match(self, r, d):
        order = d["booking"]
        amount = Amount.of(order.loads.get(house=r.house))
        covered = list(order.recoveries.filter(house=r.house))

        def missing(i):
            return Amount(
                i.missing["pieces"], Decimal(i.missing["weight"]), Decimal(i.missing["volume"])
            )

        used = sum((missing(i) for i in covered), Amount())
        demand((used + missing(r)).fits(amount), "该补运批次未覆盖差异件重或已匹配其他记录。")
        demand(
            not order.hops.filter(active=True, arrive__gt=d["at"]).exists(),
            "核对时刻早于补运到货。",
        )
        close(self.req, r, d["at"], r.pieces, d["evidence"], order)

    @command(
        "resolve",
        "核实处理结果|Resolve variance",
        [instant("at", "处理时刻|Resolution time"), proof("核实及处理依据|Resolution evidence")],
        when=lambda r: r.state == "open" and r.kind in ("irregular", "extra", "damage"),
        roles=LEADS,
        style="primary",
    )
    def resolve(self, r, d):
        close(self.req, r, d["at"], r.pieces, d["evidence"])

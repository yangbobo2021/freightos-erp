# SPDX-FileCopyrightText: 2026 yangbobo2021
import re
from copy import copy
from datetime import timedelta

from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import Conflict, record_event, revise
from ..boards.base import (
    Board,
    command,
    group,
    label,
    link,
    note,
    option,
    page,
    register,
    state,
    suggestions,
    table,
)
from ..boards.forms import airport, choice, code, instant, proof, text
from .common import (
    ACTIVE,
    BOOKING,
    FIELDS,
    PLANNING,
    SEGMENT,
    Amount,
    clock,
    demand,
    lane,
    local_time,
    task,
)
from .models import Flight
from .planner import active_hops, capacity, hash_values, log_event

TIMES = (
    instant("cutoff", "承运截止|Carrier cutoff", station="origin"),
    instant("depart", "计划起飞|Departure", station="origin"),
    instant("arrive", "计划到达|Arrival", station="destination"),
)


def check_code(value):
    demand(re.fullmatch(r"[A-Z0-9]{2,3}[0-9]{1,5}[A-Z]?", value), "请填写承运人代码和航班号。")


def check_schedule(d):
    demand(
        (not d["cutoff"] or d["cutoff"] <= d["depart"]) and d["depart"] < d["arrive"],
        "请按承运截止、起飞、到达的时刻顺序填写。",
    )
    demand(
        d["arrive"] - d["depart"] <= timedelta(days=3),
        "单一航段超过 72 小时，请核对所用时区和经停航段。",
    )


def planned(f):
    return f.state == "scheduled"


def live(f):
    return [h for h in f.hops.all() if h.active and h.booking.state in ACTIVE]


def check_change(f, d):
    bookings = live(f)
    demand(all(not h.depart for h in bookings), "有货物已经登机启运，请保留实际航段记录。")
    proposed = {k: d[k] or getattr(f, k) for k in ("cutoff", "depart", "arrive")}
    check_schedule(proposed)
    cancel = d["operation"] == "cancel"
    if not cancel:
        demand(any(v != getattr(f, k) for k, v in proposed.items()), "请录入新的起降或截止时刻。")
    else:
        demand(all(not d[k] for k in proposed), "停航不能同时修改时刻。")
    impacted = []
    for h in bookings:
        if (
            h.partner
            and not cancel
            and proposed["depart"] == f.depart
            and proposed["arrive"] == f.arrive
        ):
            continue
        order = h.booking
        sequence = active_hops(order)
        # Use the same remaining-journey rule as rebooking. A landed
        # sector's actual handover may rule out the next planned departure.
        chain = []
        for hop in sequence:
            if hop.depart:
                continue
            flight = hop.flight
            if hop.pk == h.pk:
                flight = copy(flight)
                for k, value in proposed.items():
                    setattr(flight, k, value)
            chain.append(flight)
        conflict = cancel
        if not cancel:
            from .bookings import check_remaining

            try:
                check_remaining(
                    order,
                    chain,
                    order.min_transfer,
                    partner={s.flight_id for s in sequence if s.partner},
                )
            except ValidationError:
                conflict = True
        impacted.append((order, conflict))
    signature = hash_values(
        f.pk,
        f.version,
        d["operation"],
        proposed,
        d["evidence"],
        sorted([(b.pk, b.version, flag) for b, flag in impacted]),
    )
    return proposed, cancel, impacted, signature


def apply_change(req, r, d):
    proposed, cancel, affected, key = check_change(r, d)
    if key != d["snapshot"]:
        raise Conflict("变更依据或影响对象已变化，请重新核对。")
    before = {k: getattr(r, k) for k in proposed}
    revise(r, state="cancelled" if cancel else "scheduled", change=d["evidence"], **proposed)
    record_event(
        req,
        r,
        "schedule_change",
        before=before,
        after=proposed,
        cancelled=cancel,
        evidence=d["evidence"],
    )
    rows = []
    jobs = {}
    for order, conflict in affected:
        log_event(req, order, "change", d["evidence"], review=True)
        status = "停航" if cancel else "新到达 " + local_time(r.arrive, r.destination)
        for load in order.loads.select_related("house__shipment__owner"):
            follow = task(
                req,
                load.house.shipment,
                f"核对航班 {r.code} · {order.number}",
                f"{r.code} · {status}。{'请重新安排剩余航段。' if conflict else '请确认衔接并核对客户时限。'}\n{d['evidence']}",
                f"flight-{order.pk}-{r.pk}-{r.version}",
            )
            job = load.house.shipment
            jobs[job.pk] = job
            rows.append(
                dict(id=follow.pk, number=follow.number, shipment=job.number, owner=follow.owner_id)
            )
        record_event(
            req,
            order,
            "schedule_review",
            flight=r.code,
            rebooking=conflict,
            notice=d["evidence"],
        )

    from ..dispatches.service import job_changed

    for job in jobs.values():
        job_changed(req, job)
    return dict(version=r.version, tasks=rows)


@register
class Flights(Board):
    module = "air"
    slug = "flights"
    title = "航班与舱位|Flight inventory"
    noun = "航班|Flight"
    subtitle = "起降均按机场当地时间显示，容量为可销售的商业舱位|Local airport clocks and sellable capacity"
    model = Flight
    write = PLANNING
    states = {
        "scheduled": "可用|Scheduled",
        "cancelled": "停航|Cancelled",
        "closed": "已结班|Closed",
    }
    order = ("-depart", "code")
    search = ("number", "carrier", "code", "origin", "destination", "aircraft", "terminal")
    filters = {"origin": "origin", "destination": "destination", "carrier": "carrier"}
    prefetch = ("hops__booking",)
    columns = (
        "航班|Flight",
        "机场|Route",
        "起飞·当地|Depart local",
        "到达·当地|Arrive local",
        "剩余件重体积|Remaining",
        "状态|Status",
    )

    def row(self, r):
        return [
            link(r, self.slug, "code", r.carrier),
            lane(r.origin, r.destination),
            clock(r.depart, r.origin),
            clock(r.arrive, r.destination),
            label("仅跟踪|Tracking only")
            if not r.inventory
            else capacity(r).show()
            if planned(r)
            else "",
            state(r.state, self.states),
        ]

    def overview(self, q):
        open_flights = q.filter(state="scheduled")
        data = open_flights.filter(inventory=True).aggregate(p=Sum("pieces"), w=Sum("weight"))
        return page(
            metrics=[
                ("计划航班|Scheduled", open_flights.count()),
                ("仅跟踪|Tracking only", open_flights.filter(inventory=False).count()),
                ("登记总件数|Total pieces", data["p"] or 0),
                ("登记舱位 kg|Total kg", format(data["w"] or 0, ".3f")),
            ]
        )

    def headline(self, r):
        return f"{r.code} · {lane(r.origin, r.destination)}"

    def display(self, r):
        free = capacity(r)
        units = r.units.all()
        hops = live(r)
        notes = []
        if not r.inventory:
            notes.append(
                note(
                    "该班次仅用于跟踪外部订舱，没有可分配舱位。|This service tracks partner bookings. No inventory is available."
                )
            )
        if self.req.member.role in PLANNING:
            if any(h.booking.review for h in hops) or r.recoveries.exists():
                notes.append(
                    note(
                        "核对待办订舱、联合改配和历史回执|Coordinate open bookings and review rebooking receipts",
                        to=f"/flight-recovery/{r.pk}",
                    )
                )
        return page(
            group(
                "航班资料|Schedule",
                [
                    ("编号|ID", r.number),
                    ("承运人|Carrier", r.carrier),
                    ("机型|Aircraft", r.aircraft),
                    ("货站|Terminal", r.terminal),
                    ("截止|Cutoff", clock(r.cutoff, r.origin) if r.cutoff else ""),
                    ("起飞|Departure", clock(r.depart, r.origin)),
                    ("到达|Arrival", clock(r.arrive, r.destination)),
                    (
                        "登记总舱位|Total capacity",
                        Amount.of(r).show() if r.inventory else label("仅跟踪|Tracking only"),
                    ),
                    ("数据来源|Source", r.reference),
                    ("变更凭据|Last notice", r.change),
                ],
            ),
            table(
                "相关订舱|Related bookings",
                [
                    "订舱|Booking",
                    "订舱方|Booked by",
                    "货量|Freight",
                    "状态|State",
                    "交接|Custody",
                    "须处理|Review",
                ],
                [
                    [
                        link(h.booking, "air-bookings"),
                        label("代理|Agent" if h.partner else "本公司|Our desk"),
                        Amount.of(h.booking).show(),
                        state(h.booking.state, BOOKING),
                        state(h.state, SEGMENT),
                        label("改期|Change", "review") if h.booking.review else "",
                    ]
                    for h in hops
                ],
            ),
            table(
                "集装器|ULD",
                ["编号|ID", "自重 kg|Tare", "总重上限 kg|Limit", "容积上限 m³|Volume"],
                [
                    [
                        link(u, "air-units", "code"),
                        str(u.tare),
                        str(u.gross_limit),
                        str(u.cube_limit),
                    ]
                    for u in units
                ],
            ),
            metrics=[
                ("可用件数|Open pieces", free.pieces),
                ("余重 kg|Open kg", str(free.weight)),
                ("余容 m³|Open m³", str(free.volume)),
                ("在用订舱|Bookings", len(hops)),
            ]
            if planned(r) and r.inventory
            else [],
            notes=notes,
            extra={
                "inventory": r.inventory,
                "remaining": free.payload() if planned(r) else Amount().payload(),
                "depart": r.depart,
                "arrive": r.arrive,
            },
        )

    @command(
        "new",
        "登记航班|Add flight",
        [
            code("code", "航班号|Flight number", 16),
            text("carrier", "实际承运人|Operating carrier", 100),
            text("aircraft", "机型|Aircraft", 60),
            text("terminal", "货站|Terminal", 120, False),
            airport("origin", "起飞机场|From"),
            airport("destination", "到达机场|To"),
            *TIMES,
            *FIELDS,
            text("reference", "航班及可售舱位依据|Space source", 160),
        ],
        create=True,
        style="primary",
        help="填写已确认的可售舱位。截止与起飞默认使用起飞机场时间，到达使用目的机场时间。|Enter confirmed capacity. Cutoff and departure use the origin airport clock. Arrival uses destination time.",
    )
    def add_flight(self, obj, d):
        check_schedule(d)
        check_code(d["code"])
        demand(d["origin"] != d["destination"], "起降机场不能相同。")
        return self.add(Flight, "FL", **d)

    def changes(self, r):
        return [
            choice(
                "operation",
                "变更|Change",
                {"reschedule": "调整班期|Reschedule", "cancel": "停航|Cancel flight"},
                default="reschedule",
            ),
            instant("cutoff", "新截止|Revised cutoff", False, station=r.origin),
            instant("depart", "新起飞|Revised departure", False, station=r.origin),
            instant("arrive", "新到达|Revised arrival", False, station=r.destination),
            proof("承运通知|Carrier notice"),
        ]

    @command(
        "impact",
        "核对班期变更|Review schedule change",
        "changes",
        when=planned,
        preview=True,
        style="ai",
        help="只填变化的时刻。系统先检查所有受影响订舱及衔接。|Enter changed times only. Check bookings and connections before applying.",
    )
    def impact(self, r, d):
        proposed, cancel, affected, key = check_change(r, d)
        impact = table(
            "影响范围|Impact",
            ("订舱|Booking", "主单|Master", "货量|Freight", "衔接|Connections"),
            [
                [
                    link(b, "air-bookings"),
                    b.file.waybill.code,
                    Amount.of(b).show(),
                    label("需改配|Rebook", "review") if flag else label("待复核|Confirm"),
                ]
                for b, flag in affected
            ],
        )
        details = group(
            "变更后|Updated schedule",
            [
                ("起飞|Depart", clock(proposed["depart"], r.origin)),
                ("到达|Arrive", clock(proposed["arrive"], r.destination)),
            ],
        )
        plan = option(
            "停航|Cancel flight" if cancel else "更新班期|Apply schedule",
            f"涉及 {len(affected)} 份订舱，将逐票派发核对任务。|{len(affected)} bookings affected. Tasks will be assigned by shipment.",
            {**d, "snapshot": key},
            [impact] if cancel else [details, impact],
        )
        return suggestions(
            "apply",
            [plan],
            "仅更新本公司记录，不代替承运人改签。|Updates internal records only. Rebooking remains subject to confirmation.",
        )

    def apply_fields(self, r):
        return [*self.changes(r), text("snapshot", "核对版本|Plan revision", 64, readonly=True)]

    @command("apply", "确认变更|Apply change", "apply_fields", when=planned, style="hidden")
    def apply(self, r, d):
        apply_change(self.req, r, d)

    @command(
        "allot",
        "登记本公司舱位|Open local inventory",
        [
            instant("cutoff", "我方承运截止|Our cutoff"),
            text("aircraft", "机型|Aircraft", 60),
            *FIELDS,
            proof("商业舱位依据|Local allotment evidence", "reference", 160),
        ],
        when=lambda r: planned(r) and not r.inventory,
        help="仅登记另行取得的商业配额。代理已订货量保持独立。|Record a separately confirmed allotment. Partner bookings stay separate.",
    )
    def allot(self, r, d):
        demand(
            not any(h.depart for h in live(r)) and timezone.now() < d["cutoff"] <= r.depart,
            "请核对本公司可用配额的有效期和实际起飞。",
        )
        demand(not r.aircraft or r.aircraft == d["aircraft"], "机型不符，请先核实班次。")
        record_event(
            self.req,
            r,
            "allocate_inventory",
            previous=r.reference,
            reference=d["reference"],
            capacity=Amount.of(d).payload(),
        )
        revise(r, inventory=True, **d)

    @command(
        "capacity",
        "调整舱位|Update capacity",
        [*FIELDS, proof("配额调整凭据|Allocation revision")],
        when=lambda r: planned(r) and r.inventory,
    )
    def capacity_change(self, r, d):
        demand(all(not h.depart for h in live(r)), "航班已起飞，不能调整舱位。")
        used = Amount.of(r) - capacity(r)
        demand(used.fits(Amount.of(d)), "新舱位低于已占用量。")
        record_event(
            self.req,
            r,
            "capacity_change",
            before=Amount.of(r).payload(),
            after=Amount.of(d).payload(),
        )
        revise(r, **Amount.of(d).data())

    @command("close", "结班|Close flight", [proof()], when=planned)
    def close(self, r, d):
        demand(all(h.state == "completed" for h in live(r)), "该航班仍有未核对的交接。")
        revise(r, state="closed")

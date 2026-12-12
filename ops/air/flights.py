# SPDX-FileCopyrightText: 2026 yangbobo2021
import re
from datetime import timedelta

from django.db.models import Sum
from rest_framework.exceptions import ValidationError

from ..access import Conflict, record_event, revise
from ..boards.base import (
    Board,
    command,
    group,
    label,
    link,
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
from .planner import active_hops, capacity, feasible, hash_values, log_event

TIMES = (
    instant("cutoff", "承运截止|Carrier cutoff"),
    instant("depart", "计划起飞|Departure"),
    instant("arrive", "计划到达|Arrival"),
)


def check_schedule(d):
    demand(d["cutoff"] <= d["depart"] < d["arrive"], "请按承运截止、起飞、到达的时刻顺序填写。")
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
        order = h.booking
        sequence = active_hops(order)
        chain = [s.flight for s in sequence]
        replacement = chain[h.sequence - 1]
        for k, v in proposed.items():
            setattr(replacement, k, v)
        conflict = cancel
        if not cancel:
            try:
                c = order.file.consol
                feasible(
                    chain,
                    c.origin,
                    c.destination,
                    Amount.of(order),
                    order.min_transfer,
                    True,
                    order.pk,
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
            capacity(r).show() if planned(r) else "",
            state(r.state, self.states),
        ]

    def overview(self, q):
        open_flights = q.filter(state="scheduled")
        data = open_flights.aggregate(p=Sum("pieces"), w=Sum("weight"))
        return page(
            metrics=[
                ("计划航班|Scheduled", open_flights.count()),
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
        return page(
            group(
                "航班资料|Schedule",
                [
                    ("编号|ID", r.number),
                    ("承运人|Carrier", r.carrier),
                    ("机型|Aircraft", r.aircraft),
                    ("货站|Terminal", r.terminal),
                    ("截止|Cutoff", clock(r.cutoff, r.origin)),
                    ("起飞|Departure", clock(r.depart, r.origin)),
                    ("到达|Arrival", clock(r.arrive, r.destination)),
                    ("登记总舱位|Total capacity", Amount.of(r).show()),
                    ("数据来源|Source", r.reference),
                    ("变更凭据|Last notice", r.change),
                ],
            ),
            table(
                "舱位占用|Allocations",
                ["订舱|Booking", "预占|Capacity", "状态|State", "交接|Custody", "须处理|Review"],
                [
                    [
                        link(h.booking, "air-bookings"),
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
            if planned(r)
            else [],
            extra={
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
        help="填写承运方确认的可分配件数、毛重与体积。时间可跨日。|Use confirmed sellable pieces, weight and volume. Dates can span time zones.",
    )
    def add_flight(self, obj, d):
        check_schedule(d)
        demand(
            re.fullmatch(r"[A-Z0-9]{2,3}[0-9]{1,5}[A-Z]?", d["code"]), "请填写承运人代码和航班号。"
        )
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
            instant("cutoff", "新截止|Revised cutoff", False),
            instant("depart", "新起飞|Revised departure", False),
            instant("arrive", "新到达|Revised arrival", False),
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
        proposed, cancel, affected, key = check_change(r, d)
        if key != d["snapshot"]:
            raise Conflict("变更依据或影响对象已变化，请重新核对。")
        before = {k: getattr(r, k) for k in proposed}
        revise(r, state="cancelled" if cancel else "scheduled", change=d["evidence"], **proposed)
        record_event(
            self.req,
            r,
            "schedule_change",
            before=before,
            after=proposed,
            cancelled=cancel,
            evidence=d["evidence"],
        )
        for order, conflict in affected:
            log_event(self.req, order, "change", d["evidence"], review=True)
            status = "停航" if cancel else "新到达 " + local_time(r.arrive, r.destination)
            for load in order.loads.select_related("house__shipment__owner"):
                task(
                    self.req,
                    load.house.shipment,
                    f"核对航班 {r.code} · {order.number}",
                    f"{r.code} · {status}。{'请重新安排剩余航段。' if conflict else '请确认衔接并核对客户时限。'}\\n{d['evidence']}",
                    f"flight-{order.pk}-{r.pk}-{r.version}",
                )
            record_event(
                self.req,
                order,
                "schedule_review",
                flight=r.code,
                rebooking=conflict,
                notice=d["evidence"],
            )

    @command(
        "capacity",
        "调整舱位|Update capacity",
        [*FIELDS, proof("配额调整凭据|Allocation revision")],
        when=planned,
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

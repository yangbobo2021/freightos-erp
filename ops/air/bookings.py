# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..access import Conflict, record_event, revise
from ..boards.base import (
    Board,
    command,
    external,
    group,
    label,
    link,
    note,
    option,
    page,
    stamp,
    state,
    suggestions,
    table,
)
from ..boards.forms import instant, proof, text, validate
from ..models import Task
from ..planning import SNAPSHOT, seal, unseal
from . import evidence, partner
from .common import BOOKING, PLANNING, SEGMENT, Amount, clock, complete, demand, lane
from .models import AirBooking, Hop
from .planner import (
    ROUTE,
    SCHEDULE,
    SEARCH,
    active_hops,
    chosen,
    feasible,
    log_event,
    plan,
    start_of,
    touch,
)

EVENTS = {
    "timing": "申请或答复时刻补正|Response times updated",
    "change": "班期变更|Schedule change",
    "accept": "承运确认|Confirmed",
    "decline": "承运拒绝|Rejected",
    "cancel": "取消|Cancelled",
    "replace": "改配|Rebooked",
    "check": "衔接核对|Connection checked",
    "unpack": "撤回配载|Packing reversed",
    "incident": "异常|Incident",
    "short": "短装|Short shipped",
    "station": "地勤收运|Handler accepted",
    "withdraw": "撤销地勤收运|Handler cancelled",
}


def next_hop(order):
    return next((h for h in active_hops(order) if h.state != "completed"), None)


def upcoming(order):
    return order.state in ("requested", "confirmed", "travelling")


def uncommitted(order):
    return order.state in ("requested", "confirmed")


def replaceable(order):
    return upcoming(order) and any(not h.depart for h in active_hops(order))


def ensure_unpacked(hops):
    for hop in hops:
        demand(
            not hop.accepted and not hop.packing.filter(active=True).exists(),
            "请先核对实物并撤回原配载或地勤收运。",
        )


def finish_reviews(req, order, reason):
    for t in Task.objects.filter(
        workspace=req.workspace, source__startswith=f"flight-{order.pk}-", completed_at=None
    ):
        complete(req, t, reason)


def release_capacity(req, order, reason, status, action, **fields):
    current = active_hops(order)
    ensure_unpacked(current)
    for hop in current:
        revise(hop, active=False, retired=reason)
    touch([h.flight for h in current])
    log_event(req, order, action, reason, reason=reason, state=status, review=False, **fields)
    finish_reviews(req, order, reason)
    revise(order.file)


def check_remaining(order, chain, minutes, *, partner=()):
    origin, at, done = start_of(order)
    demand(len(done) + len(chain) <= 4, "本次订舱最多包含四段。")
    demand(
        not {h.flight.origin for h in done}.intersection(f.destination for f in chain),
        "不可重复经过已飞起点。",
    )
    feasible(
        chain,
        origin,
        order.file.consol.destination,
        Amount.of(order),
        minutes,
        True,
        order.pk,
        at,
        partner=partner,
    )
    return done


AGENT_CHANGE = [
    text("prealert", "代理通知号|Agent change reference", 160),
    partner.SECTORS,
    SCHEDULE[0],
    proof("代理改订回执|Agent confirmation"),
]


def agent_replaceable(order):
    return replaceable(order) and all(h.partner for h in active_hops(order) if not h.depart)


def agent_plan(board, order, inputs):
    origin, after, done = start_of(order)
    old = [h for h in active_hops(order) if not h.depart]
    ensure_unpacked(old)
    chain = partner.plan(
        board,
        inputs,
        origin=origin,
        destination=order.file.consol.destination,
        after=after,
        previous=done,
    )
    demand([s.flight_id for s in old] != [f.pk for f in chain], "航段未变，请核对原衔接。")
    return (
        chain,
        done,
        [partner.snapshot(chain), [v.version for v in old], after.isoformat() if after else None],
    )


class BookingBoard(Board):
    module = "air"
    slug = "air-bookings"
    title = "订舱与交接|Bookings & handling"
    noun = "空运订舱|Air booking"
    subtitle = "承运回复、航段、配载和交接记录|Commitments, sectors, build-up and custody"
    model = AirBooking
    write = PLANNING
    select = ("file__consol", "file__waybill", "owner__user")
    prefetch = ("hops__flight",)
    search = (
        "number",
        "file__number",
        "file__waybill__code",
        "loads__house__label",
        "request_ref",
        "confirmation",
        "hops__flight__code",
    )
    filters = {
        "file": "file_id",
        "shipment": "loads__house__shipment_id",
        "flight": "hops__flight_id",
    }
    states = BOOKING
    columns = (
        "订舱|Booking",
        "主运单|MAWB",
        "承运航班|Flights",
        "件重体积|Freight",
        "进度|State",
        "交接|Handling",
    )

    def row(self, r):
        h = next_hop(r)
        return [
            link(r, self.slug, hint=r.request_ref),
            link(r.file, "air-files", hint=r.file.waybill.code),
            " → ".join(h.flight.code for h in active_hops(r)),
            Amount.of(r).show(),
            state(r.state, BOOKING),
            label("变更待核|Review", "review")
            if r.review
            else state(h.state, SEGMENT)
            if h
            else "",
        ]

    def overview(self, query):
        return page(
            metrics=[
                ("等回复|Pending", query.filter(state="requested").count()),
                ("需核对|Changed", query.filter(review=True).count()),
                ("待出发|Confirmed", query.filter(state="confirmed").count()),
                ("运输中|Moving", query.filter(state="travelling").count()),
            ]
        )

    def display(self, r):
        segments = active_hops(r)
        upcoming_hop = next_hop(r)
        historical = [h for h in r.hops.all() if not h.active]
        loads = r.loads.select_related("house__shipment")
        notes = []
        if r.review:
            notes.append(
                note(
                    "航班发生变更，请核对原衔接或重新安排剩余航段。|Schedule changed. Confirm the existing connection or replan remaining sectors.",
                    "warning",
                )
            )
        if r.review and self.req.member.role in PLANNING:
            pending = Task.objects.filter(
                workspace=self.ws,
                source__startswith=f"flight-{r.pk}-",
                managed=True,
                completed_at=None,
            )
            sources = {key.split("-")[2] for key in pending.values_list("source", flat=True)}
            for h in segments:
                if not h.depart and str(h.flight_id) in sources:
                    notes.append(
                        note(
                            f"{h.flight.code} · 核对联合改配|{h.flight.code} · Coordinate rebooking",
                            to=f"/flight-recovery/{h.flight_id}",
                        )
                    )
        if upcoming_hop and upcoming_hop.state == "planned" and r.state != "requested":
            pending = [p.house.label for p in loads if p.pieces and not p.house.reviewed_at]
            if pending:
                names = ", ".join(pending[:4]) + ("…" if len(pending) > 4 else "")
                notes.append(
                    note(
                        f"收运前，请在航空档案复核 {names}。|Review {names} on the air file before acceptance.",
                        "warning",
                        f"/work/air-files/{r.file_id}",
                    )
                )
        if r.state == "requested":
            notes.append(
                note(
                    "已在公司内部预占，等待承运方回复。|Held internally, pending carrier response."
                )
            )
        incident = r.hops.filter(incidents__state="open").exists()
        if incident:
            notes.append(note("有待处理的货物差异。|Pending freight discrepancies.", "warning"))
        return page(
            group(
                "订舱记录|Booking",
                [
                    ("档案|Air file", link(r.file, "air-files")),
                    ("主运单|MAWB", r.file.waybill.code),
                    ("申请凭据|Request", r.request_ref),
                    ("承运人回执|Response", r.confirmation),
                    (evidence.APPLIED, stamp(r.applied_at)),
                    (evidence.ANSWERED, stamp(r.answered_at)),
                    ("系统登记|Logged", stamp(r.created_at)),
                    ("负责同事|Owner", r.owner.user.username),
                    ("最短衔接分钟|Minimum transfer", r.min_transfer),
                    ("终止原因|Reason", r.reason),
                ],
            ),
            table(
                "承运航段|Itinerary",
                [
                    "航段|Leg",
                    "订舱方|Booked by",
                    "航班|Flight",
                    "机场|Route",
                    "计划起飞|Scheduled departure",
                    "计划到达|Scheduled arrival",
                    "进度|Stage",
                    "收运|Acceptance",
                    "实际起飞|Lift",
                    "实际到达|Arrival",
                ],
                [
                    [
                        h.sequence,
                        label("代理|Agent" if h.partner else "本公司|Our desk"),
                        link(h.flight, "flights", "code", h.flight.carrier),
                        lane(h.flight.origin, h.flight.destination),
                        clock(h.flight.depart, h.flight.origin),
                        clock(h.flight.arrive, h.flight.destination),
                        state(h.state, SEGMENT),
                        stamp(h.accepted),
                        stamp(h.depart),
                        stamp(h.arrive),
                    ]
                    for h in segments
                ],
            ),
            table(
                "分单配额|Allocation",
                [
                    "运单|Waybill",
                    "单票|Shipment",
                    "件数|Pieces",
                    "毛重 kg|Gross kg",
                    "体积 m³|Cube",
                    "委托复核|Review",
                ],
                [
                    [
                        p.house.label,
                        external(p.house.shipment, "shipments"),
                        p.pieces,
                        str(p.weight),
                        str(p.volume),
                        stamp(p.house.reviewed_at),
                    ]
                    for p in loads
                ],
            ),
            *self.handling(r, segments),
            evidence.original(r),
            evidence.history(r),
            table(
                "已替换航段|Superseded",
                ["序号|Leg", "航班|Flight", "变更依据|Evidence"],
                [[h.sequence, link(h.flight, "flights", "code"), h.retired] for h in historical],
            )
            if historical
            else None,
            table(
                "处理记录|History",
                ["日期|At", "经办|By", "动作|Action", "凭据|Evidence"],
                [
                    [stamp(e["at"]), e["actor"], label(EVENTS[e["event"]]), e["receipt"]]
                    for e in r.history
                ],
            )
            if r.history
            else None,
            notes=notes,
            metrics=[
                ("当前航班|Current", upcoming_hop.flight.code if upcoming_hop else "—"),
                ("件数|Pieces", r.pieces),
                ("毛重 kg|Gross kg", str(r.weight)),
                ("体积 m³|Cube", str(r.volume)),
            ],
            extra={
                "file": r.file_id,
                "state": r.state,
                "review": r.review,
                "applied_at": r.applied_at,
                "answered_at": r.answered_at,
                "first_plan": r.first_plan,
                "segments": [
                    {"id": h.pk, "state": h.state, "flight": h.flight_id, "sequence": h.sequence}
                    for h in segments
                ],
                "loads": [
                    {"id": p.pk, "house": p.house_id, **Amount.of(p).payload()} for p in loads
                ],
            },
        )

    def handling(self, r, segments):
        return []

    def time_inputs(self, r):
        return evidence.fields(r)

    @command(
        "timing",
        "核对申请与答复时刻|Review booking times",
        "time_inputs",
        when=evidence.available,
        help="按凭据补齐时间。修改已有时刻须由主管办理，清空字段会移除该时刻。|Enter documented times. Only a lead may change existing values. Clearing a field removes the time.",
    )
    def timing(self, r, d):
        evidence.revision(self.req, r, d)

    @command(
        "accept",
        "承运确认|Confirm space",
        [
            proof("承运人确认回执|Carrier confirmation"),
            instant("answered_at", evidence.ANSWERED, False),
        ],
        when=lambda r: r.state == "requested" and not r.review,
        style="primary",
    )
    def confirm(self, r, d):
        flights = [s.flight for s in active_hops(r)]
        check_remaining(r, flights, r.min_transfer)
        log_event(
            self.req,
            r,
            "accept",
            d["evidence"],
            state="confirmed",
            confirmation=d["evidence"],
            first_plan=evidence.schedule(flights),
            **evidence.times(r.applied_at, d.get("answered_at"), responded=True),
        )
        revise(r.file)

    @command(
        "decline",
        "记录拒舱|Carrier declined",
        [proof("拒舱回执|Rejection notice"), instant("answered_at", evidence.ANSWERED, False)],
        when=lambda r: r.state == "requested",
        style="danger",
    )
    def decline(self, r, d):
        release_capacity(
            self.req,
            r,
            d["evidence"],
            "rejected",
            "decline",
            **evidence.times(r.applied_at, d.get("answered_at"), responded=True),
        )

    @command(
        "cancel",
        "取消舱位|Cancel booking",
        [proof("取消依据|Cancellation reference")],
        when=uncommitted,
        style="danger",
    )
    def cancel(self, r, d):
        release_capacity(self.req, r, d["evidence"], "cancelled", "cancel")

    @command(
        "check",
        "确认原衔接|Keep itinerary",
        [proof("更新后的承运人确认|Revised carrier evidence")],
        when=lambda r: r.review and upcoming(r),
        style="primary",
    )
    def check(self, r, d):
        chain = [h.flight for h in active_hops(r) if not h.depart]
        if chain:
            check_remaining(
                r, chain, r.min_transfer, partner={h.flight_id for h in active_hops(r) if h.partner}
            )
        log_event(self.req, r, "check", d["evidence"], review=False)
        finish_reviews(self.req, r, d["evidence"])

    @command(
        "replan",
        "重新选路|Replan",
        [*SEARCH, *SCHEDULE],
        when=replaceable,
        preview=True,
        style="ai",
    )
    def replan(self, r, d):
        return plan(self.ws, r.file, d, r)

    @command(
        "agent-change",
        "核对代理改配|Review agent reroute",
        AGENT_CHANGE,
        preview=True,
        when=agent_replaceable,
        style="ai",
        help="按代理回执登记未飞段的替代安排，保留已飞航段。|Use the agent's amended confirmation. Flown legs are retained.",
    )
    def agent_change(self, r, d):
        chain, done, signature = agent_plan(self, r, d)
        new = " → ".join(f.code for f in chain)
        inputs = dict(self.req.data)
        return suggestions(
            "agent-apply",
            [
                option(
                    [new, new],
                    [
                        f"保留 {len(done)} 个已飞段。只更新代理订舱。",
                        f"Retain {len(done)} flown sectors. Changes partner bookings only.",
                    ],
                    dict(snapshot=seal(self, r, "agent-change", [inputs, signature])),
                    [partner.schedule(chain)],
                )
            ],
        )

    @command(
        "agent-apply",
        "确认代理改配|Confirm agent reroute",
        [SNAPSHOT],
        when=agent_replaceable,
        style="hidden",
    )
    def agent_apply(self, r, d):
        raw, expected = unseal(self, r, "agent-change", d["snapshot"])
        inputs = validate(AGENT_CHANGE, self.req, r, raw)
        chain, done, actual = agent_plan(self, r, inputs)
        if expected != actual:
            raise Conflict("代理航段或交接凭据已更新，请重新核实。")
        partner.record(self, chain)
        self.swap(r, inputs, chain, done, True)
        record_event(
            self.req,
            r,
            "partner_reroute",
            reference=inputs["prealert"],
            evidence=inputs["evidence"],
            route=partner.snapshot(chain),
        )

    @command(
        "replace",
        "改配后续航段|Rebook remaining sectors",
        [*ROUTE, *SCHEDULE, proof("改订回执|Carrier change reference")],
        when=replaceable,
        help="保留已飞段。需要原申请或承运方变更依据，原候选仓位一并释放。|Flown sectors are retained. Release prior space only with documented authority.",
    )
    def replace(self, r, d):
        chain = chosen(d, r.pk)
        done = check_remaining(r, chain, d["min_transfer"])
        if not d["recorded"]:
            demand(all(f.cutoff > timezone.now() for f in chain), "有班次已超过截止时间。")
        self.swap(r, d, chain, done, False)

    def swap(self, r, d, chain, done, external):
        old = [h for h in active_hops(r) if not h.depart]
        ensure_unpacked(old)
        for h in old:
            revise(h, active=False, retired=d["evidence"])
        for i, flight in enumerate(chain, len(done) + 1):
            self.add(Hop, flight=flight, booking=r, sequence=i, partner=external)
        touch([*[h.flight for h in old], *chain])
        log_event(
            self.req, r, "replace", d["evidence"], review=False, min_transfer=d["min_transfer"]
        )
        finish_reviews(self.req, r, d["evidence"])
        revise(r.file)

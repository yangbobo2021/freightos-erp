# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reproducible flight-path planning with freight constraints and capacity accounting."""

from collections import defaultdict
from datetime import datetime, timedelta
from hashlib import sha256

from django.db.models import Prefetch
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.renderers import JSONRenderer

from ..access import Conflict, record_event, revise
from ..boards.base import link, note, option, suggestions, table
from ..boards.forms import Lookup, choice, count, flag, instant, lines, ref, text
from ..localization import message as localized
from . import evidence
from .common import ACTIVE, FIELDS, Amount, clock, demand, lane, local_time
from .models import AirBooking, AirLoad, Flight, Hop

FLIGHT_REF = Lookup(
    Flight,
    ("number", "origin", "destination", "code", "carrier"),
    lambda r: (
        f"{r.code} · {lane(r.origin, r.destination)} · {local_time(r.depart, r.origin)} · {r.number}"
    ),
    {"state": "scheduled", "inventory": True},
)

SCHEDULE = (
    count("min_transfer", "最短衔接分钟|Minimum transfer minutes", 1, 10080, default=90),
    flag(
        "recorded",
        "补录已确认舱位|Record a past confirmation",
        hint="历史补录仅供已有承运凭据使用。|Only for space already confirmed by the carrier.",
    ),
)
ROUTE = (
    lines(
        "flights",
        "承运航段（按起飞顺序）|Flight sequence",
        [ref("flight", "航班|Flight", FLIGHT_REF)],
        hi=4,
    ),
    text("snapshot", "方案校验值|Plan revision", 64, required=False, readonly=True),
)
SEARCH = (
    instant("earliest", "最早起飞|Earliest departure"),
    instant("latest", "最晚到达|Latest arrival"),
    count("via", "最多转机次数|Max transfers", 0, 3, default=2),
    choice(
        "priority",
        "偏好|Preference",
        {
            "arrival": "最早到达|Earliest arrival",
            "transfer": "减少中转|Fewer transfers",
            "buffer": "衔接余量|More connection time",
        },
        default="arrival",
    ),
)


def loads(house):
    return [x for x in house.loads.all() if x.booking.state in ACTIVE]


def remaining(house):
    return Amount.of(house) - Amount.total(loads(house))


def allocation_form(file):
    items = {}
    default = []
    for house in file.houses.order_by("id").prefetch_related("loads__booking"):
        left = remaining(house)
        if left.pieces:
            items[str(house.pk)] = f"{house.label} · {left.show()}"
            default.append({"house": str(house.pk), **left.payload()})
    if not default:
        raise ValidationError("该主单没有可分配的余量。请核实已申请或已确认的舱位。")
    return lines(
        "allocations",
        "本次分单件重|House allocations",
        [choice("house", "运单及剩余量|Waybill and balance", items), *FIELDS],
        default=default,
        hi=300,
        hint="支持按分单拆分。只保留本次需要订舱的货量。|Split houses as needed. Keep only freight for this booking.",
    )


def allocations(file, rows):
    houses = {
        r.pk: r for r in file.houses.select_related("shipment").prefetch_related("loads__booking")
    }
    result = []
    for row in rows:
        house = houses.pop(int(row["house"]), None)
        demand(house, "同一分单请合并填写。")
        part = Amount.of(row)
        remaining(house).split(part)
        result.append((house, part))
    return result


def flight_pool(ws, start, end):
    return (
        Flight.objects.filter(
            workspace=ws, state="scheduled", inventory=True, depart__gte=start, arrive__lte=end
        )
        .prefetch_related(
            Prefetch(
                "hops",
                queryset=Hop.objects.filter(active=True, booking__state__in=ACTIVE).select_related(
                    "booking"
                ),
            )
        )
        .order_by("depart", "id")
    )


def capacity(flight, skip=None):
    taken = [
        hop.booking
        for hop in flight.hops.all()
        if hop.active and not hop.partner and hop.booking.state in ACTIVE and hop.booking_id != skip
    ]
    return Amount.of(flight) - Amount.total(taken)


def active_hops(order):
    return sorted([h for h in order.hops.all() if h.active], key=lambda h: h.sequence)


def start_of(order):
    flown = [h for h in active_hops(order) if h.depart]
    if not flown:
        return order.file.consol.origin, None, flown
    last = flown[-1]
    available = last.arrive or last.flight.arrive
    if last.arrive:
        available = clear_time(last)
    return last.flight.destination, available, flown


def clear_time(hop):
    times = [hop.arrive]
    for i in hop.incidents.exclude(kind="offload"):
        if i.history:
            times.append(datetime.fromisoformat(i.history[-1]["at"]))
    return max(times)


def hash_values(*items):
    return sha256(JSONRenderer().render(items)).hexdigest()


def revision(chain, skip):
    return hash_values([(f.pk, f.version, capacity(f, skip).payload()) for f in chain])


def feasible(
    flights,
    origin,
    destination,
    amount,
    minutes,
    recorded=False,
    skip=None,
    after=None,
    now=None,
    *,
    partner=(),
):
    now = now or timezone.now()
    visited = {origin}
    cursor = origin
    demand(bool(flights), "请选择航班。")
    for f in flights:
        demand(f.state == "scheduled", "航班已停用。")
        demand(f.origin == cursor and f.destination not in visited, "航段不衔接或有回路。")
        if after:
            demand(f.depart - after >= timedelta(minutes=minutes), "未满足最短衔接时间。")
            demand(
                f.pk in partner or not f.cutoff or f.cutoff >= after,
                "上一段到达时已超过下一航段截止时刻。",
            )
        if f.pk in partner:
            demand(recorded, "外部订舱需有代理的确认凭据。")
        else:
            demand(f.inventory, "仅供跟踪的班次没有可分配的商业舱位。")
            demand(recorded or f.cutoff > now, "已超过承运人截止时间，请核实航班。")
            demand(
                amount.fits(capacity(f, skip)), localized("{0} 剩余件数、重量或体积不足。", f.code)
            )
        visited.add(f.destination)
        cursor = f.destination
        after = f.arrive
    demand(cursor == destination, "末段未到达主单目的机场。")


def itinerary_rows(flights, skip=None):
    return table(
        "航段与可用容量|Sectors and available capacity",
        [
            "航班|Flight",
            "航线|Route",
            "截止|Cutoff",
            "起飞|Departure",
            "到达|Arrival",
            "余量|Available",
        ],
        [
            [
                link(f, "flights", "code", f.carrier),
                lane(f.origin, f.destination),
                clock(f.cutoff, f.origin),
                clock(f.depart, f.origin),
                clock(f.arrive, f.destination),
                capacity(f, skip).show(),
            ]
            for f in flights
        ],
    )


def choices_for(
    ws,
    origin,
    end,
    amount,
    d,
    *,
    after=None,
    flown=(),
    skip=None,
    prefer=None,
    ready=None,
    pool=None,
    now=None,
):
    """Compare feasible registered services before or after a document is opened."""
    minutes = d["min_transfer"]
    recorded = d["recorded"]
    earliest, latest = d["earliest"], d["latest"]
    demand(
        earliest < latest <= earliest + timedelta(days=45), "请提供先后正确且不超过 45 天的时间窗。"
    )
    now = now or timezone.now()
    flights = list(flight_pool(ws, earliest, latest)[:4001]) if pool is None else pool
    demand(len(flights) <= 4000, "窗口内航班超过 4000，请缩短查询时段。")
    valid = defaultdict(list)
    excluded = {"cutoff": 0, "capacity": 0, "ready": 0}
    found = []
    for f in flights:
        if pool is not None and (f.depart < earliest or f.arrive > latest):
            continue
        if f.cutoff <= now and not recorded:
            excluded["cutoff"] += 1
        elif ready and f.origin == origin and timezone.localdate(f.cutoff) < ready:
            excluded["ready"] += 1
        elif not amount.fits(capacity(f, skip)):
            excluded["capacity"] += 1
        else:
            valid[f.origin].append(f)
    steps = 0

    def walk(port, when, seen, chain):
        nonlocal steps
        for f in valid[port]:
            steps += 1
            if steps > 60000:
                raise ValidationError("候选衔接过多，请缩小起降时间窗或减少转机次数。")
            if f.destination in seen or (
                when and (f.depart - when < timedelta(minutes=minutes) or f.cutoff < when)
            ):
                continue
            nxt = (*chain, f)
            if f.destination == end:
                found.append(nxt)
            elif len(nxt) <= d["via"] and len(nxt) + len(flown) < 4:
                walk(f.destination, f.arrive, seen | {f.destination}, nxt)

    demand(end != origin and len(flown) < 4, "已无可规划的后续航段。")
    walk(origin, after, {origin, *(h.flight.origin for h in flown)}, ())

    def buffer(chain):
        gaps = [
            int((f.depart - g.arrive).total_seconds() / 60) - minutes
            for g, f in zip(chain, chain[1:], strict=False)
        ]
        if after:
            gaps.append(int((chain[0].depart - after).total_seconds() / 60) - minutes)
        return min(gaps) if gaps else None

    def score(chain):
        arrival = chain[-1].arrive
        margin = buffer(chain)
        policy = d["priority"]
        key = {
            "arrival": arrival,
            "transfer": len(chain),
            "buffer": -margin if margin is not None else -100000,
        }[policy]
        return (
            prefer(chain) if prefer else (),
            key,
            arrival,
            len(chain),
            tuple(f.pk for f in chain),
        )

    found.sort(key=score)
    return found, buffer, excluded


def plan(ws, file, d, order=None):
    if order:
        origin, after, flown = start_of(order)
        skip = order.pk
        amount = Amount.of(order)
        payload = {}
    else:
        origin, after, flown = file.consol.origin, None, []
        skip = None
        pairs = allocations(file, d["allocations"])
        amount = sum((p for _, p in pairs), Amount())
        payload = {"allocations": [{"house": str(h.pk), **p.payload()} for h, p in pairs]}
    minutes = d["min_transfer"]
    recorded = d["recorded"]
    end = file.consol.destination
    found, buffer, excluded = choices_for(
        ws, origin, end, amount, d, after=after, flown=flown, skip=skip
    )
    choices = []
    for i, chain in enumerate(found[:12]):
        arrive = local_time(chain[-1].arrive, end)
        margin = buffer(chain)
        description = f"{len(chain)} 段 · {end[-3:]} {arrive} 到达|{len(chain)} sectors · {end[-3:]} arrival {arrive}"
        if margin is not None:
            zh, en = description.split("|")
            description = f"{zh} · 衔接余量 {margin} 分钟|{en} · {margin} min spare"
        choices.append(
            option(
                " → ".join(f.code for f in chain),
                description,
                {
                    **payload,
                    "flights": [{"flight": f.pk} for f in chain],
                    "min_transfer": minutes,
                    "recorded": recorded,
                    "snapshot": revision(chain, skip),
                },
                [itinerary_rows(chain, skip)],
                "优先方案|Top match" if not i else "可选|Alternative",
            )
        )
    notes = []
    if not found:
        notes.append(
            note(
                "无可行衔接。可延长窗口、拆分货量或补充已确认的舱位。|No feasible connection. Widen the window, split the freight or enter confirmed space.",
                "warning",
            )
        )
    if recorded:
        notes.append(
            note(
                "当前为承运确认补录，请核对原始凭据。|Historical entry. Check the original commitment.",
                "warning",
            )
        )
    explanation = (
        f"{amount.show()} · {len(found)} 条可行路径，展示前 {len(choices)} 条。窗口内排除截止航班 {excluded['cutoff']}，余量不足 {excluded['capacity']}。"
        f"|{amount.show()} · Showing {len(choices)} of {len(found)} feasible paths. {excluded['cutoff']} past cutoff, {excluded['capacity']} below capacity in the window."
    )
    return suggestions("replace" if order else "request", choices, explanation, notes)


def chosen(d, skip=None):
    flights = [row["flight"] for row in d["flights"]]
    if d["snapshot"] and d["snapshot"] != revision(flights, skip):
        raise Conflict("计划或余量已变化，请刷新后重新选路。")
    return flights


def log_event(req, order, action, value, *, previous=None, **fields):
    history = [
        *order.history,
        {
            "at": timezone.now().isoformat(),
            "actor": req.user.username,
            "event": action,
            "receipt": value,
            **({"previous": previous} if previous is not None else {}),
        },
    ]
    revise(order, history=history, **fields)


def touch(flights):
    for flight in {f.pk: f for f in flights}.values():
        # A revised capacity invalidates unconfirmed planning results.
        flight.refresh_from_db()
        revise(flight)


def build(board, file, d, *, partner=False):
    pairs = allocations(file, d["allocations"])
    from ..billing.exposure import guard

    guard(board.ws, [h.shipment for h, _ in pairs], "booking")
    total = sum((a for h, a in pairs), Amount())
    c = file.consol
    flights = chosen(d)
    feasible(
        flights,
        c.origin,
        c.destination,
        total,
        d["min_transfer"],
        d["recorded"],
        partner={f.pk for f in flights} if partner else (),
    )
    recorded = d["recorded"]
    if recorded:
        demand(d["confirmation"], "补录已确认舱位需要承运人回执。")
    else:
        demand(not d["confirmation"], "新申请请待取得承运回复后单独确认。")
    order = board.add(
        AirBooking,
        "AB",
        file=file,
        request_ref=d["request_ref"],
        min_transfer=d["min_transfer"],
        owner=board.req.member,
        state="confirmed" if recorded else "requested",
        confirmation=d["confirmation"],
        first_plan=evidence.schedule(flights) if recorded else [],
        **evidence.times(d.get("applied_at"), d.get("answered_at"), responded=recorded),
        **total.data(),
    )
    for house, part in pairs:
        board.add(AirLoad, booking=order, house=house, **part.data())
    for i, f in enumerate(flights, 1):
        board.add(Hop, booking=order, flight=f, sequence=i, partner=partner)
    touch(flights)
    record_event(
        board.req,
        order,
        "booking_request",
        basis=d["request_ref"],
        confirmed=recorded,
        applied_at=order.applied_at,
        answered_at=order.answered_at,
        partner=partner,
        origin=c.origin,
        destination=c.destination,
        flights=[f.number for f in flights],
        allocations=[(h.label, p.payload()) for h, p in pairs],
    )
    return order

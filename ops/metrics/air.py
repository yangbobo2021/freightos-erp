# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Count bookings at order grain and carriage at operating segment grain."""

from datetime import datetime

from django.db.models import Exists, OuterRef, Prefetch
from django.utils import timezone

from ..air.common import BOOKING, SEGMENT
from ..air.evidence import logged_response
from ..air.models import AirAdvice, AirBooking, AirLoad, Hop
from .definitions import (
    LANE,
    Fact,
    Measure,
    Report,
    count,
    dim,
    distinct,
    extra,
    lane,
    mean,
    rate,
    who,
)
from .desk import hours


def local(t):
    return timezone.localtime(t).isoformat(timespec="minutes") if t else None


def loads():
    return AirLoad.objects.select_related("house__shipment").order_by("pk")


def houses(parcels):
    return [
        extra(
            "分单或直单|House or direct",
            p.house.label or p.house.shipment.number,
            f"/shipments/{p.house.shipment_id}",
        )
        for p in parcels
    ]


def house_ids(parcels):
    return tuple(p.house.shipment_id for p in parcels)


def source(partner):
    return dim("partner", "代理|Agent") if partner else dim("desk", "本公司|Our desk")


def bookings(ws, q):
    column = {"created": "created_at", "applied": "applied_at", "answered": "answered_at"}[q.by]
    orders = (
        AirBooking.objects.filter(workspace=ws, **q.window(column, True))
        .annotate(partner=Exists(AirAdvice.objects.filter(booking_id=OuterRef("pk"))))
        .select_related("file__consol", "owner__user")
        .prefetch_related(
            Prefetch("loads", loads()),
            Prefetch(
                "hops",
                Hop.objects.filter(active=True)
                .only("booking_id", "arrive", "sequence")
                .order_by("sequence"),
                to_attr="current_hops",
            ),
        )
        .order_by("-" + column, "-pk")
    )
    for b in orders.iterator(chunk_size=200):
        master = b.file.consol
        response = logged_response(b)
        accepted = bool(b.confirmation)
        timed = hours(b.applied_at, b.answered_at)
        decided = accepted or b.state == "rejected"
        events = {e["event"] for e in b.history}
        original = datetime.fromisoformat(b.first_plan[-1]["arrive"]) if b.first_plan else None
        actual = b.current_hops[-1].arrive if b.current_hops else None
        attached = list(b.loads.all())
        dims = dict(
            **lane(master),
            carrier=dim(master.carrier),
            direction=dim(master.direction),
            owner=who(b.owner),
            booked_by=source(b.partner),
            state=dim(b.state, BOOKING[b.state]),
            office=dim(ws.pk, ws.name),
        )
        vals = dict(
            files=(b.file_id,),
            jobs=house_ids(attached),
            accepted=accepted,
            rejected=b.state == "rejected",
            received=accepted and response is None,
            confirmed=accepted if accepted or b.state == "rejected" else None,
            waiting=b.state == "requested",
            cancelled=b.state == "cancelled",
            review=b.review,
            response=hours(b.created_at, response),
            actual_response=timed,
            time_coverage=timed is not None if decided else None,
            untimed=decided and timed is None,
            rebooked="replace" in events,
            flagged="change" in events,
            original_ontime=punctual(actual, original) if original else None,
            original_delay=minutes(actual, original) if original else None,
            pieces=b.pieces,
            kg=b.weight,
            cbm=b.volume,
        )
        registered = (
            extra("申请登记|Recorded", local(b.created_at)),
            extra("回执登记|Reply logged", local(response)),
        )
        documented = (
            extra("实际申请|Actual request", local(b.applied_at)),
            extra("实际首次答复|Actual first response", local(b.answered_at)),
        )
        comparison = (
            extra(
                "首次确认末程航班|First confirmed final flight",
                b.first_plan[-1]["code"] if b.first_plan else None,
            ),
            extra("首次确认预计到达|First confirmed ETA", local(original)),
            extra("末程实际到达|Actual final arrival", local(actual)),
        )
        notes = [
            extra("主单|MAWB", master.mbl or b.file.number, f"/work/air-files/{b.file_id}"),
            *registered,
            *documented,
            *comparison,
            *houses(attached),
        ]
        yield Fact(
            timezone.localdate(getattr(b, column)),
            b.number,
            f"/work/air-bookings/{b.pk}",
            dims,
            vals,
            notes,
            master.mbl,
            source={
                "response": registered,
                "actual_response": documented,
                "time_coverage": documented,
                "untimed": documented,
                "original_ontime": comparison,
                "original_delay": comparison,
            },
        )


def punctual(real, planned):
    return real <= planned if real else None


def minutes(real, planned):
    if real is None:
        return None
    return hours(planned, real) * 60 if real > planned else 0


def activity(ws, q):
    column = {
        "depart": "depart",
        "arrive": "arrive",
        "plan": "flight__depart",
        "eta": "flight__arrive",
    }[q.by]
    movements = (
        Hop.objects.filter(
            workspace=ws,
            active=True,
            booking__state__in=("confirmed", "travelling", "arrived"),
            **q.window(column, True),
        )
        .select_related("booking__file__consol", "flight")
        .prefetch_related(Prefetch("booking__loads", loads()))
        .order_by("-" + column, "-pk")
    )
    for h in movements.iterator(chunk_size=200):
        b = h.booking
        f = h.flight
        c = b.file.consol
        principal = h.sequence == 1
        attached = list(b.loads.all())
        dims = dict(
            **lane(f),
            carrier=dim(f.carrier),
            direction=dim(c.direction),
            state=dim(h.state, SEGMENT[h.state]),
            leg=dim("first", "首程|First leg") if principal else dim("transfer", "中转|Connecting"),
            aircraft=dim(f.aircraft),
            booked_by=source(h.partner),
            flight=dim(f.code),
            office=dim(ws.pk, ws.name),
        )
        vals = dict(
            flights=(f.pk,),
            files=(b.file_id,),
            jobs=house_ids(attached),
            bookings=(b.pk,),
            airborne=(f.pk,) if h.depart else (),
            carried=house_ids(attached) if h.depart else (),
            departed=h.depart is not None,
            pieces=b.pieces if h.depart else 0,
            kg=b.weight if h.depart else 0,
            cbm=b.volume if h.depart else 0,
            first_kg=b.weight if principal and h.depart else 0,
            first_pieces=b.pieces if principal and h.depart else 0,
            planned_kg=b.weight,
            change=b.review,
            cancelled_flight=f.state == "cancelled",
            dep_ontime=punctual(h.depart, f.depart),
            arr_ontime=punctual(h.arrive, f.arrive),
            dep_delay=minutes(h.depart, f.depart),
            arr_delay=minutes(h.arrive, f.arrive),
        )
        notes = [
            extra("承运航班|Operating flight", f.code, f"/work/flights/{f.pk}"),
            extra("主单|MAWB", c.mbl or b.file.number, f"/work/air-files/{b.file_id}"),
            extra("航段|Segment", str(h.sequence) + " · " + f.origin + " → " + f.destination),
            extra("计划起飞|Scheduled departure", local(f.depart)),
            extra("实际起飞|Departed", local(h.depart)),
            extra("计划到达|Scheduled arrival", local(f.arrive)),
            extra("实际到达|Arrived", local(h.arrive)),
            *houses(attached),
        ]
        on = {"depart": h.depart, "arrive": h.arrive, "plan": f.depart, "eta": f.arrive}[q.by]
        yield Fact(
            timezone.localdate(on),
            b.number + " / " + str(h.sequence),
            f"/work/air-bookings/{b.pk}",
            dims,
            vals,
            notes,
            f.code,
        )


AIR = Report(
    "air",
    "空运订舱|Air bookings",
    "按主单承运人及全程起讫地统计，每批只计一次。实际响应采用凭据时刻，系统登记用时另列。|By master carrier and through lane. Each lot counts once. Actual response time uses documented timestamps. Logging intervals are separate.",
    {
        "created": "订舱登记日|Recorded",
        "applied": "实际申请日|Requested",
        "answered": "实际首次答复日|First response",
    },
    ("carrier", *LANE, "booked_by", "owner", "direction", "state", "office"),
    (
        count("orders", "订舱批次|Bookings"),
        distinct("files", "主单作业|Master files"),
        distinct("jobs", "关联单票|Jobs"),
        Measure("accepted", "曾获确认|Ever confirmed"),
        Measure("received", "补录确认|Prior confirmations"),
        Measure("rejected", "拒舱|Declined"),
        Measure("waiting", "待确认|Pending"),
        Measure("cancelled", "取消|Cancelled"),
        Measure("review", "待复核|Review needed"),
        rate(
            "confirmed",
            "承运确认率|Acceptance",
            "已确认在已确认和已拒绝批次中的比例。包含确认后取消。|Confirmed among confirmed and declined orders, including post-confirmation cancellations.",
        ),
        mean(
            "actual_response",
            "平均实际响应时长|Actual response time",
            "h",
            "按凭据上的申请至首次确认或拒舱时刻计算，补录时也须有两个时刻。|From actual request to first acceptance or rejection. Both documented times are required, including prior confirmations.",
        ),
        rate(
            "time_coverage",
            "响应时刻齐备率|Response time coverage",
            "曾确认和已拒绝的批次中，实际申请和首次答复时刻齐备的占比。|Confirmed or declined bookings with both actual timestamps.",
        ),
        Measure(
            "untimed",
            "响应时刻不全|Missing response times",
            note="仅计曾确认或拒舱且缺少至少一个实际时刻的批次。|Only accepted or declined bookings missing at least one actual time.",
        ),
        mean(
            "response",
            "平均回复登记用时|Reply logging interval",
            "h",
            "从申请登记到首次确认或拒绝登记。|From registration to first acceptance or decline.",
        ),
        Measure(
            "flagged",
            "曾触发复核|Flagged for review",
            note="因班期或衔接变动触发过复核的订舱批次，复核完成仍计入。|Booking lots with schedule or connection alerts, including resolved reviews.",
        ),
        Measure(
            "rebooked",
            "曾改配批次|Rebooked lots",
            note="记录过航段替换的订舱批次，多次替换只计一次。|One per booking with at least one itinerary replacement.",
        ),
        rate(
            "original_ontime",
            "原订到达准点率|On time vs first confirmation",
            "对比首次确认时的末程预计到达与有效末程实际到达，改配仍沿用首次确认。缺少任一时刻的批次不计。|Actual final arrival against the first confirmed itinerary, including after rebooking. Both timestamps are required.",
        ),
        mean(
            "original_delay",
            "原订平均到达延误|Delay vs first confirmation",
            "分钟|min",
            "按有原订末程到达计划和实际到达的批次计算，提前或准时为零。|All lots with original and actual arrival times. Early and on-time arrivals count as zero.",
        ),
        Measure("pieces", "登记件数|Recorded pieces"),
        Measure("kg", "登记毛重|Recorded weight", "kg", places=3),
        Measure("cbm", "登记体积|Recorded volume", "m³", places=3),
    ),
    bookings,
    "carrier",
    "confirmed",
)

FLIGHTS = Report(
    "flights",
    "航司与航班|Airline activity",
    "按承运航段与配载批次统计。航班、单票与主单分别去重。起飞件重按航段累加，中转会重复承运，首程指标只计首次起飞。准点按当前航班计划与实际登记时刻比较。|By active operating segment and booking lot. Flights, jobs and files are distinct. Flown weight counts each leg. First-leg figures exclude connecting sectors. Punctuality uses the current schedule.",
    {
        "depart": "实际起飞日|Actual departure",
        "arrive": "实际抵达日|Actual arrival",
        "plan": "计划起飞日|Scheduled departure",
        "eta": "计划抵达日|Scheduled arrival",
    },
    ("carrier", *LANE, "booked_by", "flight", "aircraft", "leg", "state", "direction", "office"),
    (
        count("legs", "批次航段|Lot segments"),
        distinct("flights", "航班数|Flights"),
        distinct("airborne", "已起飞航班|Flights departed"),
        distinct(
            "carried",
            "实际承运票数|Jobs flown",
            "在所选范围内按已起飞航段的单票去重。一票拆批或中转仍只计一票。|Distinct shipments on departed segments within this scope. Split lots and transfers are counted once.",
        ),
        distinct("files", "主单作业|Master files"),
        distinct("jobs", "关联单票|Jobs"),
        distinct("bookings", "订舱批次|Bookings"),
        Measure("departed", "已起飞批次航段|Departed lot segments"),
        Measure("pieces", "航段件数|Flown pieces"),
        Measure("kg", "航段承运毛重|Flown weight", "kg", places=3),
        Measure("cbm", "航段体积|Flown volume", "m³", places=3),
        Measure("first_kg", "首程毛重|First-leg weight", "kg", places=3),
        Measure("first_pieces", "首程件数|First-leg pieces"),
        Measure("planned_kg", "航段配载毛重|Planned weight", "kg", places=3),
        Measure("change", "待复核航段|For review"),
        Measure("cancelled_flight", "航班取消待处理|On cancelled flights"),
        rate("dep_ontime", "批次起飞准点率|On-time departures"),
        rate("arr_ontime", "批次到达准点率|On-time arrivals"),
        mean("dep_delay", "批次平均起飞延误|Departure delay", "分钟|min"),
        mean("arr_delay", "批次平均到达延误|Arrival delay", "分钟|min"),
    ),
    activity,
    "carrier",
    "kg",
)

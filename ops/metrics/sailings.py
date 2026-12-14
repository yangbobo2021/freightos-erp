# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Sea bookings with a carrier commitment, compared against formal voyage events."""

from datetime import date

from django.db.models import Case, F, OuterRef, Prefetch, Q, Subquery, TextField, When
from django.db.models.fields.json import KT, KeyTextTransform
from django.utils import timezone

from ..sea.models import Booking, CarrierRequest, VoyageEvent
from ..sea.progress import CALL_MODES
from ..sea.service import path
from .definitions import Fact, Measure, Report, count, dim, extra, mean, rate
from .jobs import lag, punctual
from .ocean import DIMS, dimensions

DATES = {
    "eta": "当前计划抵港日|Current ETA",
    "etd": "当前计划离港日|Current ETD",
    "original_eta": "原订抵港日|Original ETA",
    "original_etd": "原订离港日|Original ETD",
    "arrival": "实船抵港日|Actual vessel arrival",
    "departure": "实船离港日|Actual vessel departure",
}
PLAN = ("vessel", "voyage", "etd", "eta")


def bookings(ws, q):
    # Corrections before first acceptance and accepted cancellations are not commitments.
    approved = (
        CarrierRequest.objects.filter(workspace=ws, reply="accept")
        .exclude(kind="cancel")
        .order_by("seq")
    )
    first = approved.filter(booking_id=OuterRef("pk"))
    local = Q(partner_space=False, carrier_ref__gt="")
    incoming = Q(partner_space=True, advice__workspace=ws, advice__withdrawn="")
    rows = (
        Booking.objects.filter(
            local | incoming, workspace=ws, consol__workspace=ws, consol__mode__in=CALL_MODES
        )
        .exclude(state__in=("draft", "cancelled", "rejected"))
        .select_related("consol")
        .annotate(**{"advice_" + k: KeyTextTransform(k, F("advice__snapshot")) for k in PLAN})
        .prefetch_related(
            Prefetch(
                "requests",
                approved.annotate(**{"plan_" + k: KT("snapshot__" + k) for k in PLAN}).only(
                    "pk", "booking_id", "seq", "reply_time"
                ),
                to_attr="confirmations",
            ),
            Prefetch(
                "voyage_events",
                VoyageEvent.objects.filter(workspace=ws).only(
                    "booking_id", "stage", "vessel", "voyage", "at", "port"
                ),
                to_attr="calls",
            ),
        )
    )
    if q.by.startswith("original_"):
        key = q.by.removeprefix("original_")
        original = Case(
            When(partner_space=True, then=F("advice_" + key)),
            default=Subquery(first.annotate(d=KT("snapshot__" + key)).values("d")[:1]),
            output_field=TextField(),
        )
        rows = rows.alias(cohort=original).filter(cohort__range=(str(q.previous), str(q.end)))
        field = "cohort"
    elif q.by in ("arrival", "departure"):
        rows = rows.filter(
            voyage_events__stage="arrived" if q.by == "arrival" else "departed",
            voyage_events__workspace=ws,
            **q.window("voyage_events__at", True),
        )
        field = "voyage_events__at"
    else:
        field = "consol__" + q.by
        rows = rows.filter(**q.window(field))
    return rows.order_by("-" + field, "-pk").iterator(chunk_size=200)


def commitment(obj, prefix):
    return {key: getattr(obj, prefix + key) for key in PLAN}


def original(booking):
    if booking.partner_space:
        return commitment(booking, "advice_")
    if booking.confirmations:
        return commitment(booking.confirmations[0], "plan_")


def event_text(event):
    if not event:
        return None
    time = timezone.localtime(event.at).isoformat(timespec="minutes")
    return f"{event.vessel} · {event.voyage} · {event.port} · {time}"


def rows(ws, q):
    for b in bookings(ws, q):
        old = original(b)
        if not old:
            continue
        last = commitment(b.confirmations[-1], "plan_") if b.confirmations else old
        c = b.consol
        current = {k: str(getattr(c, k)) for k in PLAN}
        events = {v.stage: v for v in b.calls}
        dep, arr = events.get("departed"), events.get("arrived")
        days = {
            "original_etd": date.fromisoformat(old["etd"]) if old["etd"] else None,
            "original_eta": date.fromisoformat(old["eta"]) if old["eta"] else None,
            "etd": c.etd,
            "eta": c.eta,
            "departure": timezone.localdate(dep.at) if dep else None,
            "arrival": timezone.localdate(arr.at) if arr else None,
        }
        if not (chosen := days[q.by]):
            continue
        dims = dimensions(ws, b)
        dims.update(
            vessel=dim(c.vessel),
            voyage=dim(c.voyage),
            booked_by=dim("partner", "代理|Agent")
            if b.partner_space
            else dim("desk", "本公司|Our desk"),
        )
        values = dict(
            changed=old != current,
            pending=last != current,
            switched=(old["vessel"], old["voyage"]) != (c.vessel, c.voyage),
        )
        for side, plan, actual in [("dep", "etd", "departure"), ("arr", "eta", "arrival")]:
            observed, start, now = days[actual], days["original_" + plan], days[plan]
            values[side + "_recorded"] = observed is not None
            values[side + "_missing"] = observed is None and now < q.today
            for basis, target in [("original", start), ("current", now)]:
                values[side + "_" + basis] = punctual(observed, target)
                values[side + "_" + basis + "_delay"] = lag(observed, target)
        details = [
            extra("集运|Consolidation", c.number, f"/consols/{c.pk}"),
            extra("主提单|Master B/L", c.mbl),
            extra("原订船名航次|Original vessel and voyage", f"{old['vessel']} · {old['voyage']}"),
            extra("原订离港日|Original ETD", old["etd"]),
            extra("原订抵港日|Original ETA", old["eta"]),
            extra(
                "最近确认船名航次|Last confirmed vessel and voyage",
                f"{last['vessel']} · {last['voyage']}",
            ),
            extra("最近确认离港日|Last confirmed ETD", last["etd"]),
            extra("最近确认抵港日|Last confirmed ETA", last["eta"]),
            extra("当前计划离港日|Current ETD", c.etd),
            extra("当前计划抵港日|Current ETA", c.eta),
            extra("实际离港|Departure event", event_text(dep)),
            extra("实际抵港|Arrival event", event_text(arr)),
        ]
        yield Fact(
            chosen,
            b.number,
            path(b),
            dims,
            values,
            details,
            " ".join(
                x
                for x in [
                    c.number,
                    c.mbl,
                    b.service_ref,
                    b.carrier_ref,
                    old["vessel"],
                    old["voyage"],
                ]
                if x
            ),
            source=days,
        )


SAILINGS = Report(
    "sailings",
    "海运和内河船期表现|Sea and river schedule reliability",
    "每份已确认且未撤销的订舱计一次。实船回执按机构当地日与原订及当前计划分别比较。未登记回执的订舱不计入准点率。|One observation per confirmed, uncancelled booking. Compare actual vessel events on local business dates to original and current plans. Missing events are excluded from punctuality.",
    DATES,
    (*DIMS, "vessel", "voyage", "booked_by"),
    (
        count("bookings", "有确认的订舱数|Committed bookings"),
        Measure("changed", "船期与原订不同|Changed since first confirmation"),
        Measure("switched", "船名或航次与原订不同|Different vessel or voyage"),
        Measure("pending", "计划与最近确认不符|Plan differs from last confirmation"),
        Measure("dep_recorded", "有实船离港回执|Departure recorded"),
        Measure("arr_recorded", "有实船抵港回执|Arrival recorded"),
        Measure("dep_missing", "逾期缺离港回执|Overdue departure evidence"),
        Measure("arr_missing", "逾期缺抵港回执|Overdue arrival evidence"),
        rate(
            "dep_original",
            "按原订离港准点率|Departure punctuality vs original ETD",
            "第一份承运确认或代理预报中的离港日。|Use the first accepted booking or original partner advice.",
        ),
        rate(
            "arr_original",
            "按原订抵港准点率|Arrival punctuality vs original ETA",
            "第一份承运确认或代理预报中的抵港日。|Use the first accepted booking or original partner advice.",
        ),
        rate("dep_current", "按当前计划离港准点率|Departure punctuality vs current ETD"),
        rate("arr_current", "按当前计划抵港准点率|Arrival punctuality vs current ETA"),
        mean("dep_original_delay", "较原订平均离港延误|Mean departure delay vs original ETD"),
        mean("arr_original_delay", "较原订平均抵港延误|Mean arrival delay vs original ETA"),
        mean("dep_current_delay", "较当前计划平均离港延误|Mean departure delay vs current ETD"),
        mean("arr_current_delay", "较当前计划平均抵港延误|Mean arrival delay vs current ETA"),
    ),
    rows,
    "carrier",
    "arr_original",
)

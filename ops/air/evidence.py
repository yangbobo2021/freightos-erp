# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Dating a carrier response and a schedule requires evidence, separate from data entry."""

from datetime import datetime

from django.utils import timezone

from ..access import LEADS, record_event, require
from ..boards.base import stamp, table
from ..boards.forms import instant, proof
from ..models import Stage
from .common import clock, demand, lane

APPLIED = "实际申请时刻|Actual request time"
ANSWERED = "实际首次答复时刻|Actual first reply time"


def schedule(flights):
    return [
        dict(
            number=f.number,
            code=f.code,
            carrier=f.carrier,
            origin=f.origin,
            destination=f.destination,
            depart=f.depart.isoformat(),
            arrive=f.arrive.isoformat(),
        )
        for f in flights
    ]


def original(order):
    if not order.first_plan:
        return
    return table(
        "首次确认航段|First confirmed itinerary",
        [
            "航班|Flight",
            "承运人|Carrier",
            "航段|Route",
            "当时计划起飞|Original departure",
            "当时计划到达|Original arrival",
        ],
        [
            [
                x["code"],
                x["carrier"],
                lane(x["origin"], x["destination"]),
                clock(datetime.fromisoformat(x["depart"]), x["origin"]),
                clock(datetime.fromisoformat(x["arrive"]), x["destination"]),
            ]
            for x in order.first_plan
        ],
    )


def response(order):
    return bool(order.confirmation) or order.state == "rejected"


def logged_response(order):
    reply = next((item for item in order.history if item["event"] in ("accept", "decline")), None)
    return datetime.fromisoformat(reply["at"]) if reply else None


def times(applied, answered, *, responded):
    demand(not answered or responded, "未取得承运确认或拒舱回执，不能记录答复时刻。")
    now = timezone.now()
    demand(
        not any(x and x > now for x in (applied, answered)),
        "承运凭据的申请或答复时刻不能晚于现在。",
    )
    demand(not applied or not answered or answered >= applied, "承运人首次答复时刻早于申请。")
    return dict(applied_at=applied, answered_at=answered)


def available(order):
    return (
        order.file.state == "open"
        and not order.loads.filter(
            house__shipment__stage__in=(Stage.CANCELLED, Stage.CLOSED)
        ).exists()
    )


def fields(order):
    return [
        instant(
            "applied_at",
            APPLIED,
            False,
            default=order.applied_at.isoformat() if order.applied_at else None,
        ),
        *(
            [
                instant(
                    "answered_at",
                    ANSWERED,
                    False,
                    default=order.answered_at.isoformat() if order.answered_at else None,
                )
            ]
            if response(order)
            else []
        ),
        proof("承运凭据与补正原因|Carrier evidence and reason"),
    ]


def revision(req, order, d):
    from .planner import log_event

    new = times(d.get("applied_at"), d.get("answered_at"), responded=response(order))
    if response(order):
        # Preconfirmed lots had already received their reply when the record was created.
        cutoff = logged_response(order) or order.created_at
        demand(
            not any(t and t > cutoff for t in new.values()),
            "凭据时刻不能晚于首次登记答复。",
        )
    before = {k: getattr(order, k) for k in new}
    demand(before != new, "申请与答复时刻没有变化。")
    if any(v and v != new[k] for k, v in before.items()):
        require(req, LEADS)
    prior = {k: v.isoformat() if v else None for k, v in before.items()}
    log_event(req, order, "timing", d["evidence"], previous=prior, **new)
    record_event(req, order, "booking_times", before=before, after=new, evidence=d["evidence"])


def history(order):
    changes = [e for e in order.history if e["event"] == "timing"]
    if not changes:
        return
    return table(
        "时刻补正前记录|Before time corrections",
        ["更正记录日|Revision logged", "经办|By", APPLIED, ANSWERED, "依据|Evidence"],
        [
            [
                stamp(e["at"]),
                e["actor"],
                stamp(e["previous"]["applied_at"]),
                stamp(e["previous"]["answered_at"]),
                e["receipt"],
            ]
            for e in changes
        ],
    )

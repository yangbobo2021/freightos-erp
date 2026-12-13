# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Partner-confirmed services are distinct from space allocated to this office."""

from dataclasses import replace

from ..access import record_event
from ..boards.base import label, link, table
from ..boards.forms import airport, code, instant, lines, ref, text
from .common import Amount, clock, demand, lane
from .flights import check_code, check_schedule
from .models import Flight
from .planner import FLIGHT_REF, feasible

SECTORS = lines(
    "sectors",
    "代理订舱航段|Partner itinerary",
    [
        ref(
            "flight",
            "已登记的班次|Existing service",
            replace(FLIGHT_REF, limit={"state": "scheduled"}),
            False,
        ),
        code("code", "或新航班号|Or new flight code", 16, False),
        text("carrier", "实际承运人|Operating carrier", 100, False),
        airport("origin", "起飞|From", required=False),
        airport("destination", "到达|To", required=False),
        instant("depart", "计划起飞|Scheduled departure", False),
        instant("arrive", "计划到达|Scheduled arrival", False),
        text("aircraft", "已知机型|Aircraft if known", 60, False),
    ],
    hi=4,
    hint="每段选已有班次，或按凭据填写新班次、承运人、机场及起降时刻。新班次仅供跟踪。|On each sector select a service, or enter a code, carrier, airports and scheduled times. New services are tracking only.",
)


def flight(board, row, reference):
    existing = row["flight"]
    fields = {k: v for k, v in row.items() if k != "flight"}
    if existing:
        demand(not any(fields.values()), "已选航班时，其余班次资料请留空。")
        return existing
    demand(
        all(v for k, v in fields.items() if k != "aircraft"),
        "请补齐实际航班号、承运人、机场及起降时刻。",
    )
    check_code(fields["code"])
    check_schedule(dict(fields, cutoff=None))
    known = Flight.objects.filter(
        workspace=board.ws, **{k: fields[k] for k in ("code", "origin", "depart")}
    ).first()
    if known:
        demand(
            all(not v or getattr(known, k) == v for k, v in fields.items()),
            "同次航班的到达、承运人或机型不一致，请先核实。",
        )
        return known
    return Flight(
        workspace=board.ws,
        **fields,
        cutoff=None,
        inventory=False,
        reference=reference,
        **Amount().data(),
    )


def plan(board, d, *, origin=None, destination=None, after=None, previous=()):
    itinerary = [flight(board, s, d["prealert"]) for s in d["sectors"]]
    demand(len(previous) + len(itinerary) <= 4, "含已飞航段最多四段。")
    demand(
        not {h.flight.origin for h in previous}.intersection(f.destination for f in itinerary),
        "不可返回已飞航段起点。",
    )
    feasible(
        itinerary,
        origin or itinerary[0].origin,
        destination or itinerary[-1].destination,
        Amount(),
        d["min_transfer"],
        recorded=True,
        after=after,
        partner={f.pk for f in itinerary},
    )
    return itinerary


def record(board, chain):
    for f in chain:
        if f.pk:
            continue
        from ..access import next_number

        f.number = next_number(board.ws, "FL")
        f.save()
        record_event(board.req, f, "advised_flight", reference=f.reference, code=f.code)


def schedule(chain):
    return table(
        "承运人已确认的计划|Carrier-confirmed schedule",
        [
            "航班|Flight",
            "承运人|Carrier",
            "机场|Airports",
            "起飞|Departure",
            "到达|Arrival",
            "来源|Record",
        ],
        [
            [
                link(f, "flights", "code") if f.pk else f.code,
                f.carrier,
                lane(f.origin, f.destination),
                clock(f.depart, f.origin),
                clock(f.arrive, f.destination),
                label("已有航班|Existing") if f.pk else label("新增跟踪|New tracking"),
            ]
            for f in chain
        ],
    )


def snapshot(chain):
    return [
        dict(
            id=f.pk,
            version=f.version,
            code=f.code,
            carrier=f.carrier,
            origin=f.origin,
            destination=f.destination,
            depart=f.depart.isoformat(),
            arrive=f.arrive.isoformat(),
            aircraft=f.aircraft,
        )
        for f in chain
    ]

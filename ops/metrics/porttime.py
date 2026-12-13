# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Each physical load contributes once, regardless of its number of houses."""

from django.db.models import OuterRef, Subquery
from django.utils import timezone

from ..models import Stage
from ..sea.loads import STATUS
from ..sea.models import SeaEvent, SeaUnit, VoyageEvent
from .definitions import Fact, Measure, Report, count, dim, distinct, extra, mean
from .desk import hours
from .ocean import DIMS, dimensions

PHYSICAL = {
    "landed": "卸船|Discharge",
    "out": "提离|Gate out",
    "stripped": "点收|Outturn",
    "returned": "还箱|Empty return",
}
DATES = {"eta": "预计到港|Planned arrival", "arrival": "实船到港|Vessel arrival", **PHYSICAL}


def stamp(value):
    return timezone.localtime(value).isoformat(timespec="seconds") if value else None


def units(ws, q):
    arrival = VoyageEvent.objects.filter(
        workspace=ws, booking_id=OuterRef("booking_id"), stage=Stage.ARRIVED
    )
    movement = SeaEvent.objects.filter(workspace=ws, unit_id=OuterRef("pk")).order_by("-at", "-pk")
    rows = (
        SeaUnit.objects.filter(workspace=ws, state__in=["aboard", *PHYSICAL])
        .select_related("booking__consol")
        .annotate(
            arrival=Subquery(arrival.values("at")[:1]),
            **{
                stage: Subquery(movement.filter(stage=stage).values("at")[:1]) for stage in PHYSICAL
            },
        )
    )
    planned = q.by == "eta"
    column = "booking__consol__eta" if planned else q.by
    rows = rows.filter(**q.window(column, not planned)).order_by("-" + column, "pk")
    for u in rows.iterator(chunk_size=300):
        b = u.booking
        c = b.consol
        box = b.service != "loose"
        attrs = dimensions(ws, b)
        attrs.update(
            equipment=dim(u.equipment),
            state=dim(u.state, STATUS[u.state]),
            consol=dim(c.pk, c.number),
        )
        values = dict(
            booking=(b.pk,),
            missing=u.arrival is None,
            unloading=u.arrival is not None and u.landed is None,
            collecting=u.landed is not None and u.out is None,
            returning=box and u.out is not None and u.returned is None,
            before_discharge=hours(u.arrival, u.landed),
            terminal=hours(u.landed, u.out),
            empty=hours(u.out, u.returned) if box else None,
            arrival_out=hours(u.arrival, u.out),
        )
        notes = [
            extra("订舱|Booking", b.number, f"/work/ocean-bookings/{b.pk}"),
            extra("集运|Consolidation", c.number, f"/consols/{c.pk}"),
            extra("船名航次|Sailing", c.vessel + " · " + c.voyage),
            extra(DATES["eta"], c.eta),
            *[extra(DATES[name], stamp(getattr(u, name))) for name in ("arrival", *PHYSICAL)],
        ]
        yield Fact(
            c.eta if planned else timezone.localdate(getattr(u, column)),
            u.code,
            f"/work/sea-units/{u.pk}",
            attrs,
            values,
            notes,
            " ".join([u.number, b.number, b.carrier_ref, c.mbl, c.vessel, c.voyage]),
        )


PORT_TIME = Report(
    "porttime",
    "到港作业|Port handling",
    "已装船的每箱或散货批次计一次。按所选日期归属，待办数反映当前状态，时长只统计起止时刻都齐全的单元。|One row per shipped box or loose lot. The date selects the cohort. Pending counts reflect current status. Durations require both timestamps.",
    DATES,
    (*DIMS, "consol"),
    (
        count("units", "作业单元|Units"),
        Measure("unloading", "已到港待卸|Awaiting discharge"),
        Measure("collecting", "已卸待提|Awaiting collection"),
        Measure("returning", "已提待还|Awaiting empty return"),
        mean("before_discharge", "到港至卸船|Arrival to discharge", "小时|h"),
        mean("terminal", "卸船至提离|Discharge to gate out", "小时|h"),
        mean(
            "empty",
            "提离至还箱|Gate out to empty return",
            "小时|h",
            "只计应还箱的集装箱。|Excludes loose cargo.",
        ),
        mean("arrival_out", "到港至提离|Arrival to gate out", "小时|h"),
        Measure(
            "missing",
            "无实船到港时间|No vessel arrival time",
            "",
            note="未到或未录入时刻。单票日期不作为时刻使用。|Pending or missing. Shipment dates are excluded.",
        ),
        distinct("booking", "订舱数|Bookings"),
    ),
    units,
    "destination",
)

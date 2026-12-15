# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Shipment grain for trade mix, throughput, dwell and punctuality."""

from collections import defaultdict, namedtuple
from datetime import date
from decimal import Decimal

from django.db.models import OuterRef, Subquery

from ..air.timetable import plan_day
from ..models import Audit, Container, Milestone, Shipment, Stage
from ..movement import CONTAINERS
from ..opening.dates import opened
from ..sea.models import Stuffing
from .definitions import (
    JOBS,
    Fact,
    Measure,
    Report,
    count,
    dim,
    distinct,
    extra,
    mean,
    rate,
    shipment_dimensions,
)
from .query import chunks
from .receipts import MEASURES as RECEIPT_MEASURES
from .receipts import Receipts

EVENTS = {"depart": Stage.DEPARTED, "arrive": Stage.ARRIVED, "deliver": Stage.DELIVERED}
DATES = {
    "created": "建单日|Created",
    "etd": "最新计划离港日|Latest ETD",
    "eta": "最新计划抵港日|Latest ETA",
    "depart": "实际离港日|Actual departure",
    "arrive": "实际抵港日|Actual arrival",
    "deliver": "签收日|Delivered",
}
TEU = {"20": Decimal(1), "40": Decimal(2), "45": Decimal("2.25")}


# Keep the row identical for the volume, service and financial reports.
# Multiple charges and entries can refer to the same job.
JobRef = namedtuple(
    "JobRef",
    (
        "pk",
        "number",
        "origin",
        "destination",
        "mode",
        "direction",
        "category",
        "customer_id",
        "customer_name",
        "owner_id",
        "owner__user__username",
        "equipment",
        "stage",
        "incoterm",
        "consol_id",
        "consol__number",
        "consol__carrier",
    ),
)


def dimensions(j):
    owner = dim(j.owner_id, j.owner__user__username)
    return shipment_dimensions(j, owner, j.consol__number, j.consol__carrier)


def jobs(ws, query):
    q = Shipment.objects.filter(workspace=ws).exclude(stage=Stage.CANCELLED)
    if query.report.key == "feecheck":
        q = q.filter(stage__in=(Stage.DELIVERED, Stage.CLOSED))
    keys = {"etd", "eta"} if query.report.key == "service" else {query.by} & {"etd", "eta"}
    if keys:
        q = q.annotate(**{"plan_" + k: plan_day(k) for k in sorted(keys)})
    if query.by == "created":
        q = q.annotate(opened=opened()).filter(**query.window("opened"))
        order = "opened"
    elif query.by in EVENTS:
        events = Milestone.objects.filter(
            workspace=ws, shipment_id=OuterRef("pk"), stage=EVENTS[query.by]
        ).order_by("occurred_on", "id")
        q = q.annotate(cohort=Subquery(events.values("occurred_on")[:1])).filter(
            **query.window("cohort")
        )
        order = "cohort"
    else:
        order = "plan_" + query.by
        q = q.filter(**query.window(order))
    fields = list(JobRef._fields) + ["reference", order]
    if query.report.key == "feecheck":
        from ..billing.feecheck import IDENTITY

        fields.extend(IDENTITY)
    elif query.report.financial:
        fields.extend(["quote_id", "hbl"])
    elif query.report.key == "service":
        fields.extend(["packages", "consol__etd", "consol__eta", "plan_etd", "plan_eta"])
    else:
        fields.extend(["quantity", "packages", "weight", "volume", "direct"])
    rows = q.order_by("-" + order, "-pk").values_list(*dict.fromkeys(fields), named=True)
    stream = rows.iterator(chunk_size=800)
    if query.cohort is not None:
        # Filter before counting, grouping and paging without an unbounded SQL IN list.
        stream = (row for row in stream if row.pk in query.cohort)
    return chunks(stream, size=800)


def day(j, by):
    if by == "created":
        return j.opened
    if by in EVENTS:
        return j.cohort
    return getattr(j, "plan_" + by)


def timeline(ws, ids):
    dates = defaultdict(dict)
    recorded = {}
    relevant = (Stage.LOADED, *EVENTS.values())
    events = (
        Milestone.objects.filter(workspace=ws, shipment_id__in=ids, stage__in=relevant)
        .order_by("occurred_on", "id")
        .values_list("shipment_id", "stage", "occurred_on", "created_at")
    )
    for pk, stage, when, logged in events:
        dates[pk].setdefault(stage, when)
        recorded.setdefault(pk, logged)
    return dates, recorded


def boxes(ws, ids, recorded):
    # FCL sea units already point at a single-job Container. Do not count them twice.
    out = defaultdict(dict)
    for c in Container.objects.filter(workspace=ws, shipment_id__in=ids).order_by("pk"):
        loaded = recorded.get(c.shipment_id)
        if c.returned and not (loaded and c.created_at <= loaded <= c.updated_at):
            continue
        out[c.shipment_id]["c" + str(c.pk)] = extra(
            "整箱|Full container", c.code, f"/containers/{c.pk}"
        )
    loose = Stuffing.objects.filter(
        workspace=ws,
        part__shipment_id__in=ids,
        part__active=True,
        voided="",
        unit__booking__service="lcl",
    ).exclude(unit__state="void")
    for job, unit, code in loose.order_by("pk").values_list(
        "part__shipment_id", "unit_id", "unit__code"
    ):
        out[job]["u" + str(unit)] = extra("拼箱|Shared container", code, f"/work/sea-units/{unit}")
    return out


def original_plans(ws, rows):
    names = {j.pk: j.consol__number for j in rows if j.consol_id}
    original = defaultdict(dict)
    log = Audit.objects.filter(
        workspace=ws, resource="shipment", action="schedule_change", target__in=list(names)
    )
    for job, changes in log.order_by("pk").values_list("target", "changes"):
        if names[job] != changes.get("consol"):
            continue
        for key in ("etd", "eta"):
            if prior := changes.get("changes", {}).get(key, {}).get("before"):
                original[job].setdefault(key, date.fromisoformat(prior))
    return original


def job_links(j):
    return [
        extra("客户|Customer", j.customer_name, f"/customers/{j.customer_id}"),
        extra("线路|Lane", j.origin + " → " + j.destination),
        *(
            [
                extra("集运|Consolidation", j.consol__number, f"/consols/{j.consol_id}"),
                extra("承运人|Carrier", j.consol__carrier),
            ]
            if j.consol_id
            else []
        ),
    ]


def traffic(ws, q):
    for batch in jobs(ws, q):
        ids = [j.pk for j in batch]
        dates, recorded = timeline(ws, ids)
        registered = boxes(ws, ids, recorded)
        for j in batch:
            marks = dates[j.pk]
            n = j.quantity if j.equipment in CONTAINERS else 0
            actual = registered[j.pk]
            values = dict(
                pieces=j.packages,
                kg=j.weight,
                cbm=j.volume,
                planned=n,
                teu=TEU.get(j.equipment[:2], 0) * n,
                actual=tuple(actual),
                complete=all(v is not None for v in (j.packages, j.weight, j.volume)),
                missing_pieces=j.packages is None,
                missing_kg=j.weight is None,
                missing_cbm=j.volume is None,
                masters=(j.consol_id,) if j.consol_id else (),
                accounts=(j.customer_id,),
                direct=j.direct,
                departed=Stage.DEPARTED in marks,
                delivered=Stage.DELIVERED in marks,
            )
            yield Fact(
                day(j, q.by),
                j.number,
                f"/shipments/{j.pk}",
                dimensions(j),
                values,
                [
                    *job_links(j),
                    extra("装载单元|Units", f"{j.quantity} × {j.equipment}"),
                    *actual.values(),
                ],
                j.reference,
                source=(j, None),
            )


def punctual(actual, plan):
    if actual is not None and plan is not None:
        return actual <= plan


def lag(actual, plan):
    if actual is not None and plan is not None:
        return max((actual - plan).days, 0)


def service_values(j, marks, initial, today):
    etd, eta = j.plan_etd, j.plan_eta
    first_etd = initial.get("etd", j.consol__etd)
    first_eta = initial.get("eta", j.consol__eta)
    dep, arr, end = (marks.get(s) for s in EVENTS.values())
    missed_dep = bool(etd and etd < today and not dep)
    missed_arr = bool(eta and eta < today and not arr)
    wait = (end - arr).days if arr and end else None
    ongoing = (today - arr).days if arr and not end and j.stage != Stage.UNDELIVERED else None
    values = dict(
        etd_hit=punctual(dep, first_etd),
        eta_hit=punctual(arr, first_eta),
        current_etd_hit=punctual(dep, etd),
        current_eta_hit=punctual(arr, eta),
        changed=bool(initial) or bool(eta and (etd, eta) != (first_etd, first_eta)),
        pending_plan=bool(j.consol_id and eta is None),
        dep_delay=lag(dep, first_etd),
        arr_delay=lag(arr, first_eta),
        missing_dep=missed_dep,
        missing_arr=missed_arr,
        no_plan=not j.consol_id,
        delivered=bool(end),
        dwell=wait,
        awaiting=ongoing is not None,
        open_dwell=ongoing,
    )
    return values, dict(
        initial_etd=first_etd,
        initial_eta=first_eta,
        etd=etd,
        eta=eta,
        departed=dep,
        arrived=arr,
        delivered=end,
    )


def service(ws, q):
    for batch in jobs(ws, q):
        ids = [j.pk for j in batch]
        dates, _ = timeline(ws, ids)
        receipts = Receipts(ws, ids)
        original = original_plans(ws, batch)
        for j in batch:
            marks = dates[j.pk]
            values, timing = service_values(j, marks, original[j.pk], q.today)
            first_etd, first_eta = timing["initial_etd"], timing["initial_eta"]
            etd, eta = timing["etd"], timing["eta"]
            dep, arr, end = timing["departed"], timing["arrived"], timing["delivered"]
            details = [
                *job_links(j),
                extra("原计划离港|Initial ETD", first_etd),
                extra("最新计划离港|Latest ETD", etd),
                extra("实际离港|Departed", dep),
                extra("原计划抵港|Initial ETA", first_eta),
                extra("最新计划抵港|Latest ETA", eta),
                extra("实际抵港|Arrived", arr),
                extra("签收|Delivered", end),
            ]
            receipts.add(j, values, details)
            yield Fact(
                day(j, q.by),
                j.number,
                f"/shipments/{j.pk}",
                dimensions(j),
                values,
                details,
                j.reference,
                source=(j, timing),
            )


VOLUME = Report(
    "volume",
    "货量与流向|Volume & lanes",
    "未取消的单票。件重体积按单票已填数据统计，未填项另列。实箱与集运按每个统计范围独立去重。|Non-cancelled jobs. Missing measurements are listed separately. Physical containers and consolidations are distinct within each selection.",
    DATES,
    JOBS,
    (
        count("jobs", "票量|Jobs"),
        Measure("pieces", "总件数|Packages", mode="observed"),
        Measure("kg", "毛重|Gross weight", "kg", mode="observed", places=3),
        Measure("cbm", "体积|Volume", "m³", mode="observed", places=3),
        Measure(
            "planned",
            "计划箱量|Planned containers",
            note="只计集装箱型的计划数量。|Only container equipment counts.",
        ),
        Measure(
            "teu",
            "计划标准箱|Planned TEU",
            "TEU",
            places=2,
            note="20 英尺计 1，40 英尺计 2，45 英尺计 2.25。|20 ft = 1, 40 ft = 2, 45 ft = 2.25.",
        ),
        distinct(
            "actual",
            "登记实箱|Registered boxes",
            "整箱登记与已装入的拼箱。同一拼箱涉及多票时，分组不可直接相加。|FCL registrations and stuffed LCL units. Shared containers make group totals non-additive.",
        ),
        distinct("masters", "集运数|Consolidations"),
        distinct("accounts", "客户数|Customers"),
        Measure("direct", "直单票数|Direct jobs"),
        Measure("departed", "已离港|Departed"),
        Measure("delivered", "已签收|Delivered"),
        rate(
            "complete",
            "件重资料完整率|Measurement coverage",
            "件数、毛重、体积均已填的单票占比。|Jobs with pieces, weight and volume supplied.",
        ),
        Measure("missing_pieces", "缺件数|No package count"),
        Measure("missing_kg", "缺毛重|No weight"),
        Measure("missing_cbm", "缺体积|No volume"),
    ),
    traffic,
    "mode",
)

SERVICE = Report(
    "service",
    "准点与停留|Service & dwell",
    "按单票比较全程节点与计划。原计划取最初集运日期，空运建档后以全量确认的最后一批为最新计划。缺少实际或对应计划时不计其准点率。|Compare milestones with the original master schedule and current dates. Air files use the final batch once all space is confirmed. Rates require both an actual and the relevant plan.",
    {"eta": DATES["eta"], **DATES},
    JOBS,
    (
        count("jobs", "票量|Jobs"),
        rate(
            "eta_hit",
            "抵港准点率|On-time arrivals",
            "实际抵港不晚于原计划。|Arrived on or before the initial ETA.",
        ),
        rate(
            "etd_hit",
            "离港准点率|On-time departures",
            "实际离港不晚于原计划。|Left on or before the initial ETD.",
        ),
        rate("current_eta_hit", "最新计划抵港准点率|On time vs latest ETA"),
        rate("current_etd_hit", "最新计划离港准点率|On time vs latest ETD"),
        mean(
            "arr_delay",
            "平均抵港延误|Mean arrival delay",
            note="准点计零天，按原计划。|Measured against the initial plan. Early arrivals count as zero.",
        ),
        mean(
            "dep_delay",
            "平均离港延误|Mean departure delay",
            note="准点计零天，按原计划。|Measured against the initial plan. Early departures count as zero.",
        ),
        Measure("missing_arr", "抵港逾期待登记|Arrival overdue"),
        Measure("missing_dep", "离港逾期待登记|Departure overdue"),
        Measure("changed", "曾改期|Rescheduled"),
        Measure("no_plan", "未关联集运|No consolidation"),
        Measure("pending_plan", "整票计划待确认|Plan pending confirmation"),
        Measure("delivered", "已签收|Delivered"),
        mean("dwell", "抵港至签收|Arrival to delivery"),
        *RECEIPT_MEASURES,
        Measure(
            "awaiting",
            "已抵未签收|Arrived, undelivered",
            note="仅计仍待签收的单票，不含未交付结案。|Only open deliveries. Excludes jobs closed without delivery.",
        ),
        mean(
            "open_dwell",
            "仍待签收天数|Days awaiting delivery",
            note="抵达后至今天，尚待签收，不含未交付结案。|From arrival to today, for jobs still awaiting receipt.",
        ),
    ),
    service,
    "carrier",
    "eta_hit",
)

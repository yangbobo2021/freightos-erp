# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Driver-safe trip view and desk-only costs and audit evidence."""

from django.db.models import Count
from django.utils import timezone

from ..boards.base import group, label, link, note, page, stamp, state, table
from ..boards.freight import amount_text as num
from ..money import formatted
from . import cartage, matrix, path, places, plans, roster, routing
from . import common as c
from . import dispatch as a


def assignment(r, limited):
    s = r.shift
    return group(
        "调度要求|Assignment",
        [
            ("配车计划|Plan", "" if limited else link(r.plan, plans.PLANS)),
            ("班次|Duty", link(s, roster.SHIFTS)),
            ("主驾|Driver", s.driver.name if limited else c.name(s.driver)),
            ("搭班|Relief", s.partner.name if s.partner_id else ""),
            ("车辆|Vehicle", " · ".join(x.registration for x in s.units)),
            ("出发地|Start point", r.origin.code if limited else places.addr(r.origin)),
            ("收车地|End point", r.destination.code if limited else places.addr(r.destination)),
            ("计划出发|Start", stamp(r.start)),
            ("预计完成|Finish", stamp(r.end)),
            ("实际出发|Departed", stamp(r.began)),
            ("实际回场|Returned", stamp(r.ended)),
            ("起始里程|Opening km", num(r.opening)),
            ("回场里程|Closing km", num(r.closing)),
            ("备注|Notes", r.reason if not limited else ""),
        ],
    )


def cost(r):
    rate = r.snapshot["terms"]
    return group(
        "内部成本试算|Internal estimate",
        [
            ("有向路段|Matrix", link(r.plan.matrix, matrix.MATRICES, "reference")),
            ("币种|Currency", r.currency),
            ("固定成本|Fixed", rate["fixed"]),
            ("每公里|Per km", rate["per_km"]),
            ("每小时|Per hour", rate["hourly"]),
            ("通行费|Tolls", r.snapshot["toll"]),
            ("合计|Total", formatted(r.cost, r.currency)),
        ],
    )


def manifest(stops, limited):
    return table(
        "出车清单|Trip manifest",
        [
            "站序|Stop",
            "作业|Task",
            "场所|Site",
            "地址|Address",
            "委托|Order",
            "参考|Ref",
            "预约|Slot",
            "物品|Contents",
            "件数|Pcs",
            "kg",
            "箱号|Container",
            "预计时刻（当地）|Local time",
            "休息 min|Break min",
            "状态|State",
        ],
        [
            [
                x.sequence,
                label(routing.STOPS[x.kind]),
                x.place.code,
                x.place.address,
                (x.order.number if limited else link(x.order, cartage.ORDERS))
                if x.order_id
                else "",
                x.order.reference if x.order_id else "",
                (
                    x.appointment
                    if x.earliest
                    else x.order.pickup_ref
                    if x.kind == "pickup"
                    else x.order.delivery_ref
                )
                if x.order_id
                else "",
                x.order.goods if x.order_id else "",
                x.expected if x.order_id else "",
                num(x.order.gross) if x.order_id else "",
                x.order.container.code if x.order_id and x.order.container_id else "",
                places.at(x.place, x.arrival),
                x.pause,
                state(x.state, a.STATES),
            ]
            for x in stops
        ],
    )


def log(r, limited):
    rows = []
    for x in r.events.order_by("at", "pk").select_related("stop__place", "actor__user"):
        visible = not limited or x.actor_id in (r.shift.assigned_id, r.shift.relief_id)
        rows.append(
            [
                x.number,
                label(a.EVENTS[x.kind]),
                x.stop.place.code if x.stop_id else "",
                stamp(x.at),
                stamp(x.created_at),
                x.pieces or "",
                x.witness if visible else "",
                x.reference if visible else "",
                x.actor.user.username if visible else "",
                x.evidence if visible else "",
            ]
        )
    return table(
        "运次实绩|Event history",
        [
            "编号|Record",
            "作业|Event",
            "场所|Site",
            "实绩时间|Actual",
            "登记时间|Recorded",
            "件数|Pcs",
            "交接人|Custodian",
            "回执|Receipt",
            "经办人|Operator",
            "依据|Evidence",
        ],
        rows,
    )


def action(r, x):
    rows = [
        ("当前作业|Current", label(routing.STOPS[x.kind])),
        ("站序|Stop", x.sequence),
        ("进度|Progress", state(x.state, a.STATES)),
        ("场所代码|Site code", x.place.code),
        ("名称|Site", x.place.name),
        ("地址|Address", x.place.address),
        ("现场联系|Contact", x.place.contact),
        ("注意事项|Site instructions", x.place.instructions),
        ("预计到达（当地）|Local ETA", places.at(x.place, x.arrival)),
        ("实际到达|Arrival", stamp(x.arrived)),
        ("开始交接|Handling", stamp(x.started)),
    ]
    if x.kind == "stage":
        rows.extend(
            [
                ("经停分钟|Staging minutes", x.duration),
                ("经停预约|Staging appointment", x.appointment),
            ]
        )
    if o := x.order:
        lo, hi = a.allowance(x)
        rows.extend(
            [
                ("核对委托编号|Order number", o.number),
                ("委托号|Reference", o.reference),
                (
                    "窗口（当地）|Local window",
                    places.at(x.place, lo) + " → " + places.at(x.place, hi),
                ),
                (
                    "预约|Slot",
                    x.appointment
                    if x.earliest
                    else o.pickup_ref
                    if x.kind == "pickup"
                    else o.delivery_ref,
                ),
                ("已交 / 要求|Confirmed / required", f"{x.packages} / {x.expected}"),
                ("货物|Goods", o.goods),
                ("货柜|Container", o.container.code if o.container_id else ""),
                ("核定温区 °C|Temperature °C", f"{o.low} – {o.high}" if o.low is not None else ""),
                ("作业要求|Instructions", o.instructions),
            ]
        )
    return group("当前站点|Current stop", rows)


def progress(stops):
    return table(
        "计划与现场|Planned and actual",
        [
            "序号|Stop",
            "站点|Location",
            "到达|Arrival",
            "开始交接|Started",
            "实交|Pcs",
            "完成|Handed over",
            "离开|Left",
            "实际 km|Distance km",
            "里程读数|Meter",
            "到达偏差 min|Delay min",
        ],
        [
            [
                x.sequence,
                x.place.code,
                stamp(x.arrived),
                stamp(x.started),
                x.packages,
                stamp(x.handled),
                stamp(x.departed),
                x.details.get("observed_km", ""),
                num(x.meter),
                x.details.get("delay", ""),
            ]
            for x in stops
        ],
    )


def display(board, r):
    limited = board.req.member.role == c.Role.DRIVER
    stops = a.timeline(r)
    current = next((x for x in stops if x.sequence == r.current), None)
    first = assignment(r, limited)
    jobs = manifest(stops, limited)
    notes = []
    sections = []
    from . import recovery

    if r.state == "hold":
        notes.append(
            note(
                "异常已记录，暂缓后续作业，等待独立核实。|Trip held for independent review.",
                "warning",
            )
        )
    if current and r.state not in routing.END_STATES:
        sections.append(action(r, current))
        if r.shift.flagged or (
            r.plan.state == "warning" and r.latest.get("checked_plan") != r.plan.version
        ):
            notes.append(
                note(
                    "存在需复核的班次或路段变更，请联系调度。|Contact dispatch to review changes.",
                    "warning",
                )
            )
        if current.state == "planned" and timezone.now() > current.arrival:
            notes.append(
                note("本站尚未登记抵达，已超过预计到达时间。|Station arrival overdue.", "warning")
            )
    sections.extend([first, path.overview(r, stops), jobs, progress(stops), log(r, limited)])
    sections.append(
        table(
            "异常记录|Disruptions",
            [
                "事件|Issue",
                "类型|Reason",
                "涉及件数|Pending pieces",
                "决定|Decision",
                "时间|Reported",
            ],
            [
                [
                    x.number if limited else link(x, recovery.ISSUES),
                    label(recovery.REASONS[x.kind]),
                    x.pending,
                    label(recovery.CHOICES[x.decision]) if x.decision else "",
                    stamp(x.at),
                ]
                for x in r.issues.order_by("pk")
            ],
        )
    )
    if not limited:
        sections.append(cost(r))
    observed = r.ended is not None
    if observed:
        metrics = [
            ("实驶 km|Actual km", r.snapshot["actual_km"]),
            ("空驶 km|Empty km", r.snapshot["actual_empty"]),
            ("实际驾驶 min|Driving min", r.snapshot["actual_drive"]),
            ("实际等候 min|Wait min", r.snapshot["actual_wait"]),
        ]
    else:
        metrics = [
            ("行驶 km|Distance km", num(r.km)),
            ("空驶 km|Empty km", num(r.empty)),
            ("驾驶 min|Drive min", r.drive),
            ("预留休息 min|Break min", r.pause),
        ]
    return page(
        *sections,
        metrics=metrics,
        notes=notes,
        prints=[
            dict(
                title=["出车清单", "Trip manifest"],
                code=r.number,
                barcode=r.number,
                sections=[assignment(r, True), manifest(stops, True)],
                footer=[
                    "按站序交接，异常请联系调度",
                    "Follow stop order and report discrepancies to dispatch",
                ],
            )
        ]
        if r.state in a.KNOWN
        else [],
        extra=dict(
            state=r.state,
            current=r.current,
            stop=current.state if current else "",
            pieces=current.packages if current else 0,
        ),
    )


def dashboard(q):
    counts = dict(
        q.order_by()
        .values("state")
        .annotate(total=Count("id", distinct=True))
        .values_list("state", "total")
    )
    now = timezone.now()
    live = q.exclude(state__in=routing.END_STATES).order_by("start", "pk")
    trips = list(live[:24])
    rows = []
    from django.db.models import F

    from .field import FENCE, latest
    from .models import RoadStop

    by_run = {
        x.run_id: x
        for x in RoadStop.objects.filter(run__in=trips, sequence=F("run__current")).select_related(
            "place", "indication"
        )
    }
    for r in trips:
        x = by_run.get(r.pk)
        if not x:
            continue
        t = r.start if not r.began else (x.arrival if not x.arrived else x.end)
        signal = latest(r, x)
        zone = ""
        if signal:
            zone = label("读数过期|Stale" if signal["stale"] else FENCE[signal["fence"]])
        rows.append(
            [
                link(r, plans.RUNS),
                r.shift.power.registration,
                r.shift.driver.name,
                state(r.state, routing.RUN_STATES),
                x.sequence,
                x.place.code,
                label(routing.STOPS[x.kind]),
                state(x.state, a.STATES),
                stamp(t),
                zone,
                stamp(signal["eta"]) if signal else "",
                label("位置需核实|Check position", "blocked")
                if signal and not signal["stale"] and signal["status"] in ("mismatch", "review")
                else label("预估超窗|At risk", "blocked")
                if signal and not signal["stale"] and signal["status"] == "late"
                else label("待核实|Review", "blocked")
                if r.shift.flagged
                or (r.plan.state == "warning" and r.latest.get("checked_plan") != r.plan.version)
                else label("已超时|Overdue", "blocked")
                if t < now
                else label("计划内|Scheduled", "ready"),
            ]
        )
    return page(
        table(
            "在办调度 · 最早 24 次|Live dispatch · first 24",
            [
                "运次|Trip",
                "车辆|Vehicle",
                "司机|Driver",
                "状态|State",
                "站序|Stop",
                "地点|Site",
                "作业|Task",
                "进度|Progress",
                "计划时刻|Planned",
                "位置判断|Position",
                "预估到站|Live ETA",
                "提示|Alert",
            ],
            rows,
        )
        if rows
        else None,
        metrics=[
            ("待派发|Ready", counts.get("planned", 0)),
            ("待接单|Offered", counts.get("offered", 0)),
            ("已接单|Accepted", counts.get("accepted", 0)),
            ("在途|En route", counts.get("active", 0)),
            ("异常|Hold", counts.get("hold", 0)),
        ],
    )

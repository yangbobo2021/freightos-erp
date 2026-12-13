# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Generate both messages from the same outward-facing facts, never a task's free text."""

from django.db.models import Q

from ..air.timetable import facts as flights
from ..boards.forms import pair
from ..boards.freight import MODES, amount_text, ensure
from ..milestones import actual_days
from ..models import Stage
from ..movement import reached
from ..records import ensure_open
from ..sea.guards import for_job
from ..sea.service import changed
from .attachments import batch, recipient
from .common import TOPICS

STATUS = {
    "draft": "准备订舱|Preparing booking",
    "booked": "订舱已确认|Booking confirmed",
    "loaded": "已装载或收运|Loaded or accepted for transport",
    "departed": "已启运|Departed",
    "arrived": "到达目的地|Arrived at destination",
    "cleared": "已记录放行|Clearance recorded",
    "released": "已记录目的地放行|Destination clearance recorded",
    "delivered": "已签收|Delivered",
}
TIPS = {
    "confirm": "请核对订舱及预计运输安排。|Please check the booking and planned schedule.",
    "alert": "请核对以下运输预报，并告知接货或交单要求。|Please review this pre-alert and advise receipt or documentation requirements.",
    "change": "运输安排发生调整。如影响交货，请及时联系我们。|The transport schedule has changed. Please let us know if this affects your delivery plans.",
    "arrival": "货物已到达目的地。提货安排请另行确认。|The shipment has reached its destination. Please confirm collection arrangements separately.",
    "delivery": "已登记签收。如与实际收货不符，请告知差异。|Delivery has been recorded. Please advise us of any discrepancies.",
    "documents": "请核对本批随附文件并逐项回复收妥情况。|Please check the attached documents and acknowledge each item.",
    "progress": "以下为截至本次核对时的货运进度。|Here is the latest verified shipment status.",
}


def schedule(j):
    if not j.consol_id:
        return {}
    a = flights(j)
    if a:
        if a["phase"] != "confirmed":
            return {"pending": True}
        return dict(
            flights=[
                dict(
                    pieces=r["pieces"],
                    legs=[
                        {k: f[k] for k in ("code", "origin", "destination", "depart", "arrive")}
                        for f in r["flights"]
                    ],
                )
                for r in a["batches"]
            ]
        )
    if (booking := for_job(j)) and changed(booking):
        return {"pending": True}
    c = j.consol
    return dict(
        service=" ".join((c.vessel, c.voyage)).strip(),
        etd=str(c.etd),
        eta=str(c.eta),
        cutoff=str(c.cutoff or ""),
    )


def source(j):
    return (
        j.tasks.filter(
            Q(source__startswith="sailing-") | Q(source__startswith="flight-"), completed_at=None
        )
        .order_by("-pk")
        .first()
    )


def context(j, org, role, site, pack):
    ensure_open(j)
    party = recipient(j, org, role, site)
    packet = batch(pack, j, party)
    events = {key: str(day) for key, day in actual_days(j).items()}
    task = source(j)
    plan = schedule(j)
    allowed = ["progress"]
    if pack:
        allowed.append("documents")
    if reached(j, Stage.DELIVERED):
        if "delivered" in events:
            allowed.append("delivery")
    elif reached(j, Stage.ARRIVED):
        if "arrived" in events:
            allowed.append("arrival")
    else:
        if task:
            allowed.append("change")
        if reached(j, Stage.BOOKED) and "booked" in events and plan and not plan.get("pending"):
            if not reached(j, Stage.DEPARTED):
                allowed.append("confirm")
            if (j.hbl or j.direct and j.consol.mbl) and j.packages and j.weight:
                allowed.append("alert")
    return dict(
        recipient=party, pack=packet, events=events, task=task, schedule=plan, topics=allowed
    )


def outward(j, ctx, topic):
    ensure(topic in ctx["topics"], "当前运输事实或附件不足以支持此类通知，请重新核对可用方案。")
    party = ctx["recipient"]
    events = ctx["events"]
    task = ctx["task"] if topic == "change" else None
    shipment = dict(
        number=j.number,
        origin=j.origin,
        destination=j.destination,
        mode=j.mode,
        stage=j.stage,
        house=j.hbl,
        master=j.consol.mbl
        if j.consol_id and (j.direct or party["audience"] == "agent" and topic == "alert")
        else "",
        customer_ref=j.reference if party["audience"] == "customer" else "",
    )
    if topic == "alert":
        shipment.update(pieces=j.packages, kg=amount_text(j.weight), cbm=amount_text(j.volume))
        if party["audience"] == "agent":
            shipment.update(goods=j.goods, consignee=j.consignee, shipper=j.shipper)
    required = {
        "confirm": ["booked"],
        "delivery": ["delivered"],
        "arrival": ["arrived"],
        "alert": ["departed"],
    }.get(topic, [])
    times = [
        dict(key=key, day=events[key])
        for key in dict.fromkeys([*required, j.stage])
        if key in events
    ]
    plan = (
        ctx["schedule"]
        if topic in ("alert", "confirm", "change", "progress") and not reached(j, Stage.ARRIVED)
        else {}
    )
    return dict(
        recipient=party,
        company=j.workspace.name,
        shipment=shipment,
        schedule=plan,
        dates=times,
        pack=ctx["pack"],
        topic=topic,
        source=dict(id=task.pk, source=task.source, number=task.number) if task else None,
    )


def render(data, lang, addition="", ack=False):
    def pick(s):
        return pair(s)[int(lang == "en")]

    s = data["shipment"]
    topic = data["topic"]
    subject = (
        pick(TOPICS[topic]) + " · " + s["number"] + " · " + s["origin"] + " – " + s["destination"]
    )
    lines = [
        pick("您好，|Hello,"),
        "",
        pick(TIPS[topic]),
        "",
        f"{s['number']} · {pick(MODES[s['mode']])} · {s['origin']} → {s['destination']}",
    ]

    def put(label, value):
        if value:
            lines.append(pick(label) + " · " + " ".join(str(value).split()))

    for key, label in [
        ("customer_ref", "客户参考|Your reference"),
        ("house", "分单|House"),
        ("master", "主单|Master"),
        ("shipper", "发货方|Shipper"),
        ("consignee", "收货方|Consignee"),
        ("goods", "品名|Description"),
    ]:
        put(label, s.get(key))
    if "pieces" in s:
        lines.append(
            f"{s['pieces']} {pick('件|pcs')} · {s['kg']} kg"
            + (f" · {s['cbm']} m³" if s["cbm"] else "")
        )
    put("当前进度|Current status", pick(STATUS[s["stage"]]))
    for row in data["dates"]:
        put(pick(STATUS[row["key"]]), row["day"])
    plan = data["schedule"]
    if plan:
        lines.append("")
        if plan.get("pending"):
            lines.append(
                pick(
                    "运输班次正在重新核对，时间待确认。|We are reconfirming the service and schedule."
                )
            )
        else:
            lines.append(
                pick("预计安排，以承运人确认为准|Planned schedule, subject to carrier confirmation")
            )
            for r in plan.get("flights", []):
                lines.append(f"{r['pieces']} {pick('件|pcs')}")
                for f in r["legs"]:
                    put(
                        "航班|Flight",
                        f"{f['code']} · {f['origin']} {f['depart']} → {f['destination']} {f['arrive']}",
                    )
            if "etd" in plan:
                put("运输班次|Service", plan["service"])
                lines.append(f"ETD {plan['etd']} · ETA {plan['eta']}")
                if topic in ("confirm", "change"):
                    put("截止日|Cut-off", plan["cutoff"])
    if data["pack"]:
        lines.extend(["", pick("本批电子文件|Attached files")])
        lines.extend(f["name"] for f in data["pack"]["files"])
    if addition:
        lines.extend(["", addition])
    if ack and topic != "documents":
        lines.extend(
            ["", pick("请回复确认收到本通知。|Please acknowledge receipt of this notice.")]
        )
    lines.extend(["", data["company"]])
    return subject, "\n".join(lines)

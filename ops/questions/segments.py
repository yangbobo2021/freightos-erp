# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Show actual operations alongside the correct house share and planned transport."""

from ..air.common import BOOKING, CONFIRMED, INCIDENTS, SEGMENT, local_time
from ..boards.freight import MODES
from ..models import Stage
from ..sea.loads import EVENTS
from .journey import instant, joined


def by_air(j):
    t = j.t
    air = j.air
    pcs = t("件", "pcs")
    label = t("空运确认舱位", "Air capacity confirmed")
    held = f"{air['confirmed']} / {air['pieces']} {pcs}"
    j.row(label, held, joined(air["label"], air["number"]), f"/work/air-files/{air['file']}")
    for b in air["batches"]:
        status = (
            t("改期待核", "Review required") if b["review"] else t(*BOOKING[b["state"]].split("|"))
        )
        link = f"/work/air-bookings/{b['id']}"
        j.row(
            joined(t("分批订舱", "Batch"), b["number"]),
            joined(f"{b['pieces']} {pcs}", status),
            b["request"],
            link,
        )
        for f in b["flights"]:
            clocks = []
            if b["state"] in CONFIRMED and not b["review"]:
                clocks.append(t("计划 ", "Planned ") + f["depart"] + " → " + f["arrive"])
            if f["departed"]:
                clocks.append("ATD " + local_time(f["departed"], f["origin"]))
            if f["arrived"]:
                clocks.append("ATA " + local_time(f["arrived"], f["destination"]))
            j.row(
                joined(f["code"], f["origin"] + " → " + f["destination"]),
                t(*SEGMENT[f["handling"]].split("|")),
                joined(*clocks),
                link,
            )
    if air["batches"]:
        j.notes.append(
            t(
                "航段显示机场当地时间和时差。航段事件仅属于该批次，整票到达须另查单票节点。",
                "Sector times are airport local with UTC offsets. A batch arrival does not establish whole-shipment arrival.",
            )
        )
    if air["unassigned"]:
        j.notes.append(joined(t("尚未分配", "Unassigned"), f"{air['unassigned']} {pcs}"))
    for r in j.incidents:
        j.row(
            joined(t("待处理异常", "Open exception"), r.number),
            t(*INCIDENTS[r.kind].split("|")),
            joined(instant(r.occurred), f"{r.pieces} {pcs}"),
            f"/work/air-incidents/{r.pk}",
        )
    return joined(label, held)


def by_water(j):
    t = j.t
    sea = j.sea
    booking = f"/work/ocean-bookings/{sea['id']}"
    status = t("船期待核", "Schedule under review") if sea["review"] else t(*sea["status"])
    j.row(joined(t(*sea["kind"]), sea["number"]), status, sea["reference"], booking)
    for call, when in sea["calls"].items():
        if call in (Stage.ARRIVED, Stage.DEPARTED):
            label = (
                t("船舶到达", "Vessel arrived")
                if call == Stage.ARRIVED
                else t("船舶启运", "Vessel departed")
            )
            j.row(label, instant(when), sea["number"], booking)
    if next_action := sea["next"]:
        j.row(
            t("下一项核对", "Next check"),
            t(*next_action["title"]),
            sea["number"],
            next_action["to"],
        )
    if claim := sea["claim"]:
        j.row(
            t("点收差异", "Tally discrepancy"),
            claim["number"],
            t("待处理", "Open"),
            f"/work/sea-claims/{claim['id']}",
        )
    for u in sea["units"]:
        events = sorted(u["events"], key=lambda x: x["at"])
        stamp = ""
        if events:
            last = events[-1]
            stamp = joined(t(*EVENTS[last["stage"]].split("|")), instant(last["at"]))
        if u["awaiting"]:
            stamp = joined(stamp, t("转场待接收", "Custody receipt outstanding"))
        j.row(
            joined(u["code"], u["equipment"]),
            t(*u["status"]),
            joined(t(f"本票 {u['pieces']} 件", f"{u['pieces']} pcs on this shipment"), stamp),
            f"/work/sea-units/{u['id']}",
        )
    if sea["units"]:
        j.notes.append(
            t(
                "箱量只计本票有效装箱记录。出场或转场不代表已交给收货人。",
                "Unit quantities cover this shipment only. Gate-out or transfer does not establish delivery.",
            )
        )
    return joined(t(*sea["kind"]), status)


def legs(j):
    t = j.t
    for v in j.legs:
        clocks = []
        if v.departed_at:
            clocks.append("ATD " + instant(v.departed_at))
        if v.arrived_at:
            clocks.append("ATA " + instant(v.arrived_at))
        if not j.pending:
            clocks.append(
                t("计划 ", "Planned ") + instant(v.depart_at) + " → " + instant(v.arrive_at)
            )
        j.row(
            joined(str(v.sequence), t(*MODES[v.mode].split("|")), v.origin + " → " + v.destination),
            joined(v.carrier, v.service),
            joined(*clocks) or t("待核对", "Under review"),
            j.path + "?tab=legs",
        )


def carriers(j):
    t = j.t
    for r in j.orders:
        collected, received = j.actual[r["id"]]
        notes = [r["carrier"], r["tracking"]]
        if collected:
            notes.append(t("实提 ", "Collected ") + instant(collected))
        held = r["purpose"] == "last" and j.scope and (j.scope["amend"] or not j.scope["released"])
        if r["received"] and held:
            notes.append(t(f"实收 {r['received']} 件", f"Received {r['received']} pcs"))
        elif r["received"]:
            notes.append(
                t(
                    f"实收 {r['received']} / {r['packages']} 件",
                    f"Received {r['received']} / {r['packages']} pcs",
                )
            )
            remaining = r["packages"] - r["received"]
            if remaining > 0:
                notes.append(t(f"待收 {remaining} 件", f"{remaining} pcs remaining"))
        if received:
            notes.append(t("收齐 ", "Received in full ") + instant(received))
        elif held:
            notes.append(t("交付件数或委托待核对", "Quantity or instructions under review"))
        elif r["due"] and r["state"] != "hold":
            notes.append(
                (
                    t("预计交接 ", "Forecast handover ")
                    if collected
                    else t("约定提货截止 ", "Pickup due ")
                )
                + instant(r["due"])
            )
        j.row(
            joined(t(*r["kind"]), r["number"]),
            t(*r["status"]),
            joined(*notes),
            f"/work/carrier-orders/{r['id']}",
        )


def route(j):
    lines = []
    if j.air:
        lines.append(by_air(j))
    if j.sea:
        lines.append(by_water(j))
    legs(j)
    carriers(j)
    return lines

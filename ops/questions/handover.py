# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Surface known evidence and gaps. No automated permission to collect cargo."""

from ..followups import followups
from ..models import Stage
from ..sea.collection import DESTINATION
from .journey import instant, joined


def release(j):
    t = j.t
    if j.job.stage == Stage.UNDELIVERED:
        return [
            t("已按未交付结案，不再安排提货。", "Closed without delivery. No pickup is planned.")
        ]
    unknown = t("尚无凭据", "No record")
    gaps = []

    def check(label, value):
        j.row(label, value or unknown)
        if not value:
            gaps.append(label)

    check(t("整票到达", "Shipment arrival"), j.events.get(Stage.ARRIVED))
    if target := DESTINATION.get(j.job.direction):
        check(t("目的地放行节点", "Destination clearance milestone"), j.events.get(target))
    if j.scope:
        if not j.scope["released"]:
            gaps.append(t("交付件数核对", "Delivery count check"))
        elif j.scope["amend"]:
            gaps.append(t("委托更正", "Amended instructions"))
    if j.hold:
        gaps.append(t("内部放行复核", "Internal release review"))
        j.row(t("内部限制", "Internal hold"), t("待财务复核", "Finance review required"))
    for r in j.customs:
        status = t(*r["status"])
        if not r["valid"]:
            if r["state"] == "released":
                status = t("放行依据已变更，待复核", "Release evidence changed. Review required.")
            if r["required"] or r["state"] in ("released", "hold", "change"):
                gaps.append(r["number"])
        j.row(
            joined(t(*r["side"]), r["number"]),
            status,
            joined(r["country"], r["office"], r["reference"]),
            f"/work/broker-cases/{r['id']}",
        )
    if j.air:
        label = t("航空放货记录", "Air cargo release")
        if not j.air["released"]:
            gaps.append(label)
        j.row(
            label,
            instant(j.air["released"]) if j.air["released"] else unknown,
            j.air["label"],
            f"/work/air-files/{j.air['file']}",
        )
    if j.sea:
        booking = f"/work/ocean-bookings/{j.sea['id']}"
        for master in [True] if j.job.direct else [True, False]:
            label = t("主单放货", "Master release") if master else t("分单放货", "House release")
            paper = next((b for b in j.sea["papers"] if b["master"] == master), None)
            if not paper:
                gaps.append(label)
                j.row(label, unknown, j.sea["number"], booking)
                continue
            expires = paper["expires"]
            status = t(*paper["status"])
            if paper["state"] != "released" or not expires:
                gaps.append(label)
            elif expires < j.now:
                status = t("放货指令已到期", "Delivery order expired")
                gaps.append(label)
            note = joined(
                paper["reference"],
                t("有效至 ", "Valid until ") + instant(expires) if expires else "",
            )
            j.row(label, status, note, f"/work/ocean-bills/{paper['id']}")
        for u in j.sea["units"]:
            if u["awaiting"]:
                gaps.append(t("转场接收", "Custody receipt") + " " + u["code"])
            j.row(
                u["code"],
                t(*u["status"]),
                t("须核实转场接收", "Verify custody receipt") if u["awaiting"] else u["equipment"],
                f"/work/sea-units/{u['id']}",
            )
    j.row(t("整票签收", "Shipment delivery"), j.events.get(Stage.DELIVERED) or unknown)
    j.notes.append(
        t(
            "仅汇总已登记的单票、关务及交接依据。到达、出场或单独一项放行都不能代替提货授权，办理时仍须核对最新单证、收货人和适用限制。",
            "These are recorded operational facts only. Arrival, gate-out or one release does not authorize collection. Recheck current documents, recipient and restrictions before handover.",
        )
    )
    if j.job.stage == Stage.CANCELLED:
        return [t("单票已取消，记录仅供追溯。", "Shipment cancelled. Historical records only.")]
    if Stage.DELIVERED in j.events:
        return [
            t(
                "已登记整票签收，当前状态供回查。",
                "Delivery recorded. Current states are shown for review.",
            )
        ]
    gaps = list(dict.fromkeys([*gaps, *j.pending]))
    if gaps:
        return [joined(t("仍需核实", "Review required"), *gaps)]
    return [
        t(
            "请由经办人复核提货条件，未签发放货指令。",
            "Ask operations to verify collection conditions. No release order has been issued.",
        )
    ]


def work(j):
    t = j.t
    # Suppress raw account and document details. Present only action names and their sources.
    open_tasks = [
        r
        for r in j.tasks
        if j.q.req.commercial or r.source not in ("issue-estimates", "issue-settle")
    ]
    suggestions = [
        item
        for item in followups(j.job)
        if not item["task"]
        and (j.q.req.commercial or item["tab"] != "charges")
        and not (j.pending and item["code"] in ("cutoff", "arrival"))
    ]
    for r in open_tasks:
        label = t("逾期待办", "Overdue task") if r.due_on < j.q.day else t("待办", "Open task")
        j.row(
            joined(label, r.number),
            r.title,
            joined(t("截止", "Due"), instant(r.target_at) if r.target_at else r.due_on),
            f"/tasks/{r.pk}",
        )
    for s in suggestions:
        j.row(
            t("建议核对", "Suggested check"),
            t(*s["title"]),
            joined(t("建议日期", "Suggested date"), s["due_on"]),
            j.path + "?tab=" + s["tab"],
        )
    if not open_tasks and not suggestions:
        return [
            t(
                "本票暂无可见待办或系统建议。",
                "No visible tasks or suggested checks for this shipment.",
            )
        ]
    a, b = len(open_tasks), len(suggestions)
    return [t(f"待办 {a} 项，另有 {b} 项核对建议。", f"Open tasks {a} · suggested checks {b}")]

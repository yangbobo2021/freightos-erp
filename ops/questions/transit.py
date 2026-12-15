# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read-only transport answers, with an auditable distinction between plan and receipt."""

import re

from ..access import LEADS, STAFF
from ..assistant import workspace_job
from ..carriage import outturn
from ..models import Stage
from ..movement import next_step
from . import checkpoints, handover, segments
from .journey import Journey, joined
from .lookup import stage

TOPICS = {
    "delivery": ("交付件数", "Delivery quantity"),
    "job": ("单票与节点", "Shipment and milestones"),
    "air": ("空运批次", "Air batches"),
    "ocean": ("海运与放货单", "Ocean and delivery orders"),
    "legs": ("承运与分段", "Carrier and legs"),
    "release": ("放行条件", "Release checks"),
    "plan": ("计划与业务日", "Schedule and office date"),
    "tasks": ("待办", "Open tasks"),
}

NEXT = {
    "booked": ("订舱或预报", "Booking or pre-alert"),
    "loaded": ("装载或收运", "Loading or acceptance"),
    "cleared": ("关务放行", "Clearance"),
    "departed": ("启运", "Departure"),
    "arrived": ("到达", "Arrival"),
    "released": ("目的地放行", "Destination clearance"),
    "delivered": ("签收", "Delivery"),
    "closed": ("结案", "Closeout"),
}

RELEASE = re.compile(
    r"放行|放货|关务|清关|报关|交接|提货|提离|可提|拿货|换单|签收|交货|海关|\b(?:release[d]?|clearance|customs|collection|handover|pick.?up|delivered|delivery|pod)\b",
    re.I,
)
WORK = re.compile(
    r"异常|待办|任务|风险|跟进|催|接下来|下一步|问题|谁负责|\b(?:exceptions?|tasks?|risks?|next|action|problems?|attention)\b",
    re.I,
)
TIMES = re.compile(
    r"航班|改期|延误|进度|分批|船期|到港|到哪|航段|\b(?:flight|eta|etd|delays?|delayed|batches|routing|status)\b",
    re.I,
)


def sources(j):
    job, t = j.job, j.t
    if job.hbl:
        j.row(t("分单", "House"), job.hbl)
    if job.consol_id:
        c = job.consol
        j.row(
            t("主单 / 集运", "Master / Consolidation"),
            c.mbl or c.number,
            joined(c.carrier, c.number),
            f"/consols/{job.consol_id}",
        )
    if job.reference:
        j.row(t("客户参考号", "Client reference"), job.reference)
    if job.booking:
        j.row(t("订舱号", "Booking"), job.booking)
    if job.packages:
        j.row(t("本票件数", "Shipment packages"), job.packages, to=j.path + "?tab=cargo")
    for event, day in j.events.items():
        j.row(t("整票节点", "Shipment milestone"), stage(job, j.q, event), str(day))


def draft(j):
    # Deliberately construct the outward-facing message from a small whitelist.
    job, t = j.job, j.t
    route = job.origin + " → " + job.destination
    label = stage(job, j.q)
    key = job.number
    text = t(
        f"主题：{key} 运输进度\n\n您好，\n\n{route} 这票货物（{key}）目前登记为「{label}」。",
        f"Subject: Shipment update · {key}\n\nHello,\n\nThe latest recorded status for {key} ({route}) is {label}.",
    )
    if job.stage == Stage.CANCELLED:
        text += t("请忽略此前的运输计划。", " The earlier schedule no longer applies.")
    elif job.stage == Stage.UNDELIVERED:
        if not j.scope:
            text += t("未登记实物签收。", " No physical receipt was recorded.")
    elif received := j.events.get(Stage.DELIVERED):
        text += t(
            f"签收日为 {received}，如有差异请联系我们。",
            f" Delivery was recorded on {received}. Please let us know of any discrepancy.",
        )
    elif arrived := j.events.get(Stage.ARRIVED):
        text += t(
            f"实际到达日为 {arrived}，提货安排请另行确认。",
            f" Arrival was recorded on {arrived}. Please confirm collection arrangements separately.",
        )
    elif not j.eta or j.pending or j.eta < j.q.day:
        text += t(
            "我们正在核实运输安排，确认后会及时更新。",
            " We are verifying the current schedule and will update you once confirmed.",
        )
    else:
        text += t(
            f"按当前计划，预计于 {j.eta} 到达。如有调整，我们会及时通知您。",
            f" The current planned arrival date is {j.eta}. We will let you know if this changes.",
        )
    if j.scope:
        text += t("", " ") + outturn.summary(j.scope, j.q.en)
    return text + t("\n\n顺祝商祺", "\n\nBest regards")


def progress(q, source, ref, *, notice=False, check=False):
    job = workspace_job(q.ws, pk=source.pk)
    j = Journey(q, job)
    t = q.t
    current = q.prior.get("transport", {})
    digest = j.digest()
    scope = dict(transport=dict(ref=ref.public() if ref else None, digest=digest), job=job.pk)
    prior = current.get("digest")
    previous = prior if isinstance(prior, dict) and q.prior.get("job") == job.pk else {}
    changes = [
        t(*TOPICS[k]) for k, value in digest.items() if k in previous and previous[k] != value
    ]
    changed = bool(changes)
    if changed:
        j.notes.append(
            joined(
                t("运输依据已变化，请核对最新记录", "Evidence changed. Check the latest records"),
                *changes,
            )
        )
    if notice:
        j.notes.append(t("仅供核对，未发送。", "For review only. Nothing was sent."))
        return q.result(
            draft(j),
            t("客户进度草稿", "Customer update draft") + " · " + job.number,
            scope=scope,
            to=j.path,
            notes=j.notes,
            shipment=job.pk,
            changed=changed,
            options=[
                t("运输进度", "Shipment status"),
                t("核实放行和交接", "Check release and handover"),
            ],
        )
    step = next_step(job)
    todo = t(*NEXT[step]) if step else ""
    if step == Stage.BOOKED:
        todo = (
            t("进口预报", "Import pre-alert") if job.direction == "import" else t("订舱", "Booking")
        )
    if check:
        return checkpoints.answer(j, scope, changed, todo, stage(job, q), ref)
    release = bool(RELEASE.search(q.text))
    action = bool(WORK.search(q.text))
    route = not (release or action) or bool(TIMES.search(q.text))
    summary = [
        joined(job.number, job.customer_name, stage(job, q)),
        joined(job.origin + " → " + job.destination, j.timing()),
    ]
    if j.scope:
        evidence = outturn.summary(j.scope, q.en)
        summary.append(evidence)
        if j.scope["state"] != "delivered":
            final = next((o for o in j.orders if o["purpose"] == "last"), None)
            if final and final["received"]:
                summary.append(
                    t(
                        f"末端已登记实收 {final['received']} 件。",
                        f"The final carrier has receipts for {outturn.pieces(final['received'])}.",
                    )
                )
        if j.scope["amend"]:
            summary.append(
                t("派送委托尚未按核准件数更正。", "Delivery instructions need amendment.")
            )
        j.row(t("交付核对", "Delivery scope"), j.scope["number"], evidence, j.scope["link"])
    elif re.search(
        r"实收|少到|短少|签收(?:了)?(?:几件|多少件|件数)|signed quantity|received pieces|shortfall|shortage",
        q.text,
        re.I,
    ):
        final = next((o for o in j.orders if o["purpose"] == "last"), None)
        if final and final["received"]:
            summary.append(
                t(
                    f"末端已登记实收 {final['received']} 件。",
                    f"The final carrier has receipts for {outturn.pieces(final['received'])}.",
                )
            )
        else:
            summary.append(
                t(
                    "还没有可核实的末端实收件数。",
                    "No verified final receipt quantity is available.",
                )
            )
    if j.pending and job.stage != Stage.CANCELLED:
        summary.append(joined(*j.pending))
    if release:
        summary.extend(handover.release(j))
    if action:
        summary.extend(handover.work(j))
    if route:
        summary.extend(j.schedule())
        summary.extend(segments.route(j))
    elif release:
        segments.carriers(j)
    if j.hold and not release and job.stage not in Stage.terminal():
        summary.append(t("放行前需财务复核。", "Finance review required before release."))
    if step:
        summary.append(joined(t("下一项待确认", "Next to verify"), todo))
    if ref:
        j.notes.append(joined(t("按完整编号匹配", "Matched by full reference"), ref.label(q)))
    records = j.rows
    j.rows = []
    sources(j)
    options = []
    if not route:
        options.append(t("运输进度", "Shipment status"))
    if not release and job.stage != Stage.UNDELIVERED:
        options.append(t("核实放行和交接", "Check release and handover"))
    if not action:
        options.append(t("有哪些异常和待办？", "Which exceptions and tasks?"))
    if step and step != Stage.CLOSED:
        options.append(t("下一节点还缺什么？", "Check next milestone"))
    if q.req.commercial:
        options.append(t("查看本票收付", "Show all payments"))
    if q.req.member.role in LEADS and job.stage == Stage.DELIVERED:
        options.append(t("核对能否结案", "Check shipment closeout"))
    options.append(t("草拟客户进度邮件", "Draft a customer update"))
    if ref:
        options.append(t("同号其他单票", "Other matches"))
    title = (
        t("放行与交接", "Release and handover")
        if release
        else t("异常与待办", "Exceptions and tasks")
        if action
        else t("运输查询", "Shipment tracking")
    )
    return q.result(
        "\n".join(summary),
        job.number + " · " + title,
        scope=scope,
        to=j.path,
        notes=j.notes,
        rows=records[:12],
        records=records[12:] + j.rows,
        options=options,
        plan=dict(shipment=job.pk)
        if q.req.member.role in STAFF and job.stage not in Stage.terminal()
        else None,
        shipment=job.pk,
        changed=changed,
    )

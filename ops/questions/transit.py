# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Current evidence for one linked shipment. No business mutation or model call."""

from ..access import STAFF
from ..assistant import LABELS, job_answer, job_context, notice_facts, workspace_job
from ..models import Stage
from ..movement import next_step
from .lookup import stage


def progress(q, source, ref, *, notice=False):
    job = workspace_job(q.ws, pk=source.pk)
    t = q.t
    info = job_context(job, q.req)
    facts = notice_facts(info)
    track = dict(ref=ref.public() if ref else None, version=job.version)
    scope = dict(transport=track, job=job.pk)
    path = f"/shipments/{job.pk}"
    if notice:
        return q.result(
            job_answer(facts, "draft", q.en),
            t("客户进度草稿", "Customer update draft") + " · " + job.number,
            scope=scope,
            to=path,
            notes=[t("仅供核对，未发送。", "For review only. Nothing was sent.")],
            options=[t("运输进度", "Shipment status")],
        )
    summary = [
        job.number + " · " + job.customer_name + " · " + stage(job, q),
        job.origin + " → " + job.destination,
    ]
    rows = []
    notes = []
    if ref:
        notes.append(t("本次按完整编号匹配", "Matched by full reference") + " · " + ref.label(q))
    if job.hbl:
        rows.append(dict(label=t("分单", "House"), value=job.hbl, to=path))
    if job.consol_id:
        rows.append(
            dict(
                label=t("主单 / 集运", "Master / Consolidation"),
                value=job.consol.mbl or job.consol.number,
                note=job.consol.carrier + " · " + job.consol.number,
                to=f"/consols/{job.consol_id}",
            )
        )
    if job.reference:
        rows.append(dict(label=t("客户参考号", "Client reference"), value=job.reference, to=path))
    if job.booking:
        rows.append(dict(label=t("订舱号", "Booking"), value=job.booking, to=path))
    if job.packages:
        rows.append(
            dict(
                label=t("本票件数", "Shipment packages"),
                value=str(job.packages),
                to=path + "?tab=cargo",
            )
        )
    if step := next_step(job):
        summary.append(t("下一节点", "Next milestone") + " · " + t(*LABELS[step]))
    options = [t("运输进度", "Shipment status")]
    if q.req.commercial:
        options.append(t("查看本票收付", "Show all payments"))
    if ref:
        options.append(t("同号其他单票", "Other matches"))
    return q.result(
        "\n".join(summary),
        job.number + " · " + t("运输查询", "Shipment tracking"),
        scope=scope,
        to=path,
        notes=notes,
        rows=rows,
        options=options,
        plan=dict(shipment=job.pk)
        if q.req.member.role in STAFF and job.stage not in (Stage.CANCELLED, Stage.CLOSED)
        else None,
        shipment=job.pk,
    )

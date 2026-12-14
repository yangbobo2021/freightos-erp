# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Answer a single shipment close-out question using the current business conditions."""

import re

from django.utils.translation import override
from rest_framework.exceptions import ValidationError

from ..access import LEADS, positive_id, require
from ..assistant import LABELS, workspace_job
from ..closeout import inspect
from ..models import Stage

INTENT = re.compile(
    r"结案|结票|关单|关闭(?:这|该|本)?(?:一?票|单票|业务)"
    r"|\b(?:close[ -]?out|clos(?:ing|e|ed)\s+(?:(?:the|this|that|my|a)\s+)?(?:job|shipment|file|S\d{7,20})"
    r"|(?:ready to|can|could|may)\b.{0,32}?\b(?:close|closed)|(?:block|prevent)\w*\b.{0,20}?\bclosing)\b",
    re.I,
)


def answer(q, codes):
    req, t = q.req, q.t
    require(req, LEADS)
    key = req.data.get("shipment") or q.prior.get("job")
    if not codes and not key:
        raise ValidationError(
            t("请先指定一张单票核对结案。", "Select a shipment for a closeout check.")
        )
    where = dict(number=next(iter(codes))) if codes else dict(pk=positive_id(key))
    job = workspace_job(q.ws, **where)
    with override("en" if q.en else "zh-hans"):
        report = inspect(req, job)
    issues = report["issues"]
    status = LABELS[job.stage][q.en]
    options = [t("核对本票收付", "Show all payments")]
    if job.stage in Stage.terminal():
        summary = status
    elif case := report.get("disposition"):
        if issues:
            summary = t(
                "未交付结案仍有限制，请先核实下列事项。",
                "Items below still block closure without delivery.",
            )
        elif case["state"] == "review":
            summary = t(
                "请由另一位主管核对客户指示及处置依据。",
                "A different manager must verify customer instructions and disposition evidence.",
            )
        else:
            summary = t(
                "可准备未交付结案申请，需客户书面指示、处置及收付依据和独立复核。",
                "Prepare a request to close without delivery. Written customer instructions, disposition and financial evidence, and independent review are required.",
            )
        options.append(t("再次核对结案", "Recheck closeout"))
    elif job.stage != Stage.DELIVERED:
        summary = t("尚未签收，暂不能结案。", "Delivery is outstanding. Closeout is unavailable.")
        if job.stage == Stage.DRAFT and job.direction == "import":
            status = t("待预报", "Awaiting pre-alert")
        summary = status + " · " + summary
    elif report["ready"]:
        summary = t(
            "按今天的业务日期核对，当前可以提交结案。请核实凭据后由主管确认。",
            "The checks pass for today. A manager can review the evidence and submit closeout.",
        )
    else:
        summary = t(
            f"目前有 {len(issues)} 个环节待处理，暂不能结案。",
            "One area needs attention before closeout."
            if len(issues) == 1
            else f"{len(issues)} areas need attention before closeout.",
        )
        options.append(t("再次核对结案", "Recheck closeout"))
    fees = report.get("fees", {})
    missing = [s for s in fees.get("missing", []) if s not in fees["required"]]
    if missing:
        names = " / ".join(t("应收", "AR") if s == "AR" else t("应付", "AP") for s in missing)
        summary += " " + t(
            f"另请核实{names}，尚无费用或已复核的说明，本项仅提醒。",
            f"Also verify {names}. No charge or approved explanation. This is advisory.",
        )
    return q.result(
        job.number + " · " + summary,
        t("单票结案核对", "Shipment closeout"),
        scope=dict(job=job.pk),
        to=report.get("disposition", {}).get("to", f"/shipments/{job.pk}"),
        notes=[
            t(
                "只读核对，不会结案。每个环节列出首项限制，提交时按实际日期重新核对。",
                "Read only. Each area shows its first blocker. All checks run again on submission for the chosen date.",
            )
        ],
        rows=[
            dict(label=x["label"], value=t("待处理", "Blocked"), note=x["reason"], to=x["to"])
            for x in issues
        ],
        options=options,
    )

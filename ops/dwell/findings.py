# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Restrict invoice evidence to finance and auditors even on shared commercial assessments."""

from ..access import FINANCE
from ..boards.base import cell, external, group, label, stamp, table
from ..models import Role
from .filing import current_deadline, filing_status
from .models import PortInvoice
from .observed import TITLES


def authorized(req):
    return req.member.role in (*FINANCE, Role.AUDITOR)


def posted(invoice, full):
    if full:
        return invoice
    return {
        k: v
        for k, v in invoice.items()
        if k in ("invoice", "issued", "due", "issue_by", "dispute_by", "inspection")
    }


def record(row):
    return dict(
        id=row.pk,
        edition=row.edition,
        invoice=row.invoice,
        received=str(row.received),
        observed=row.document,
        source=row.readings,
        source_id=row.packet_id,
        checked_by=row.actor.user.username,
        recorded_at=row.created_at,
        signature=row.signature,
        issue_by=row.issue_by,
        file_by=row.file_by,
        held=row.held,
        checks=row.checks,
        issues=[check["code"] for check in row.checks if not check["ok"]],
    )


def evidence(c):
    return [record(r) for r in c.inspections.select_related("actor__user")]


def result(row):
    return (
        label("待核差异|On hold", "high")
        if row.held
        else label("结构相符|Fields matched", "approved")
    )


def detail(row):
    header = [
        ("原票版本|Invoice edition", row.edition),
        ("核查结果|Result", result(row)),
        ("账单号|Invoice", row.invoice),
        ("原票收件日|Received", row.received),
        ("核验最迟开票日|Issue by", row.issue_by),
        ("票载异议截止日|Stated filing deadline", row.file_by),
        ("最新异议截止日|Current filing deadline", current_deadline(row.calculation)),
        ("登记人|Checked by", row.actor.user.username),
        ("凭据|Evidence", row.document["evidence"]),
    ]
    if row.packet_id:
        header.extend(
            [
                ("应付原件|AP document", external(row.packet, "payables")),
                ("识别方式|Reading", row.readings["method"]),
                ("更正识别值依据|Correction evidence", row.document["changed"]),
            ]
        )
    if row.document.get("party_correction"):
        header.append((TITLES["party_correction"], row.document["party_correction"]))
    return group("原票与核验窗口|Invoice and deadlines", header)


def comparisons(row):
    issues = sorted(row.checks, key=lambda item: item["ok"])
    return table(
        "原票逐项核对|Invoice checks",
        ["项目|Item", "结果|Finding", "票面或凭据|As recorded", "核定或参照|Reference"],
        [
            [
                label(TITLES[item["code"]]),
                (label("已填|Recorded") if not item["expected"] else label("相符|Matched"))
                if item["ok"]
                else label("待核|Check", "high"),
                item["actual"] or "—",
                item["expected"] or "—",
            ]
            for item in issues
        ],
    )


def timeline(rows):
    return table(
        "原票核对轨迹|Invoice history",
        [
            "核算版|Calculation",
            "原票版|Edition",
            "收件日|Received",
            "账单|Invoice",
            "结果|Finding",
            "差异|Findings",
            "经办|By",
            "凭据|Evidence",
        ],
        [
            [
                r.calculation.revision,
                r.edition,
                r.received,
                r.invoice,
                result(r),
                sum(1 for issue in r.checks if not issue["ok"]),
                r.actor.user.username,
                r.document["evidence"],
            ]
            for r in rows
        ],
    )


def sections(a, c):
    hits = list(
        PortInvoice.objects.filter(
            workspace=a.workspace,
            calculation__assessment=a,
        )
        .select_related("calculation", "actor__user", "packet")
        .defer("packet__data", "packet__text", "packet__scanned")
    )
    if not hits:
        return [], None
    last = hits[0]
    log = timeline(hits)
    if not c or last.calculation_id != c.pk:
        return [log], None
    rates = table(
        "票载收费区间|Invoiced intervals",
        ["从|From", "至|Through", "每日费率|Rate per day"],
        [[b["first"], b["last"] or b["first"], b["rate"]] for b in last.document["bands"]],
    )
    return [detail(last), comparisons(last), rates, *locate(last.readings), log], record(last)


TIMELINESS = {
    "late": "申请日晚于记录期限|Filed after recorded deadline",
    "on_time": "申请日在记录期限内|Filed within recorded deadline",
    "unverified": "待核日期|Dates unverified",
    "receipt_late": "收件在期限后，申请日待核|Late receipt, filing date unknown",
}


def claim(d):
    return dict(
        id=d.pk,
        revision=d.calculation.revision if d.calculation_id else None,
        inspection=d.inspected.edition if d.inspected_id else None,
        invoice=d.inspected.invoice
        if d.inspected_id
        else d.calculation.invoice.get("invoice")
        if d.calculation_id
        else None,
        reference=d.reference,
        subject=d.subject,
        amount=str(d.amount),
        actor=d.actor.user.username,
        evidence=d.evidence,
        raised=d.raised,
        filed=d.filed,
        file_by=d.file_by,
        filing_status=filing_status(d),
        reply_by=d.reply_by,
        extensions=d.extensions,
        attempts=d.attempts,
        answered=d.answered,
        decision=d.outcome,
        correction=str(d.correction) if d.correction is not None else None,
        reduction=str(d.reduction) if d.reduction is not None else None,
        reviewer=d.closed_by.user.username if d.closed_by_id else None,
    )


def claims(c):
    return [
        claim(d)
        for d in c.claims.select_related(
            "actor__user", "closed_by__user", "calculation", "inspected"
        )
    ]


def windows(versions):
    rows = []
    for c in versions:
        for row in c.deadlines:
            notice = row.get("kind") == "notice"
            cause = (
                "无船承运人转通知|NVOCC notice"
                if notice
                else "协议延期|Agreed extension"
                if row.get("kind")
                else "原有延期|Prior extension"
            )
            rows.append(
                [
                    c.revision,
                    row.get("inspection"),
                    row.get("invoice", c.invoice.get("invoice")),
                    label(cause),
                    row.get("previous"),
                    row["through"],
                    cell(row["downstream"], f"/work/container-fees/{row['related']}")
                    if row.get("related")
                    else row.get("downstream"),
                    row.get("request"),
                    row.get("received"),
                    row.get("notified"),
                    row["by"],
                    row["evidence"],
                    stamp(row.get("at")),
                ]
            )
    if rows:
        return table(
            "申请期限变更|Filing extensions",
            [
                "核算版|Calculation",
                "原票版|Edition",
                "账单|Invoice",
                "来源|Basis",
                "原期限|Previous",
                "新期限|Through",
                "下游账单|Downstream",
                "下游异议|Dispute",
                "收件|Received",
                "通知送达|Notified",
                "经办|By",
                "依据|Evidence",
                "登记时间|Recorded",
            ],
            rows,
        )


def cases(a, rows):
    from ..money import formatted

    def value(n):
        return formatted(n, a.currency) if n is not None else ""

    data = []
    for d in rows:
        summary = claim(d)
        status = summary["filing_status"]
        data.append(
            [
                d.reference,
                summary["revision"],
                summary["inspection"],
                summary["invoice"],
                d.subject,
                value(d.amount),
                d.filed,
                d.raised,
                d.file_by,
                label(TIMELINESS[status], "high" if status in ("late", "receipt_late") else ""),
                d.reply_by,
                len(d.attempts),
                d.actor.user.username,
                d.evidence,
                " · ".join(
                    t["previous"] + " → " + t["through"] + " " + t["by"] + " " + t["evidence"]
                    for t in d.extensions
                ),
                d.answered,
                value(d.correction),
                value(d.reduction),
                d.outcome,
                summary["reviewer"],
            ]
        )
    return table(
        "异议与答复|Disputes",
        [
            "编号|Reference",
            "核算版|Calculation",
            "原票版|Edition",
            "账单|Invoice",
            "事由|Issue",
            "争议额|Disputed",
            "提出|Filed",
            "受理|Received",
            "受理时申请期限|Filing deadline at intake",
            "申请时间核对|Filing check",
            "答复期限|Reply by",
            "办理次数|Attempts",
            "经办|By",
            "申请|Evidence",
            "答复延期依据|Reply extensions",
            "实际答复|Answered",
            "票面更正|Excess corrected",
            "核定减免|Relief",
            "答复凭据|Decision",
            "核实人|Verified by",
        ],
        data,
    )


def actions(disputes):
    items = [
        [
            d.reference,
            x["attempted"],
            x["deadline"],
            label("晚于当时期限|After then-current deadline", "high")
            if x["attempted"] > x["deadline"]
            else label("期限内|Within window"),
            x["evidence"],
            x["by"],
            stamp(x["at"]),
        ]
        for d in disputes
        for x in d.attempts
    ]
    if items:
        return table(
            "办理经过|Handling history",
            [
                "申请|Dispute",
                "实际办理|Handled",
                "当时的答复期限|Reply deadline at entry",
                "时间|Timeliness",
                "凭据|Evidence",
                "经办|By",
                "登记时间|Recorded",
            ],
            items,
        )


def locate(src):
    if not src.get("format"):
        return []
    conflicts = set(src["ambiguous"])
    result = []
    values = src["values"]
    if src["warnings"]:
        result.append(
            group(
                "请核实识别提示|Check reading warnings",
                [
                    ("提示数|Warnings", len(src["warnings"])),
                    *[
                        (
                            TITLES[name],
                            label(
                                "冲突或格式不明，未带入|Conflicting or unclear. Left blank.", "high"
                            ),
                        )
                        for name in src["ambiguous"]
                    ],
                    *[
                        (
                            TITLES[name],
                            label(
                                "识别值未定位到文本行|Reading without a matching text line", "high"
                            ),
                        )
                        for name in src["unlocated"]
                    ],
                    (
                        "核实依据|Verification",
                        label(
                            "请查阅应付原件及提示，在表中说明。|Check the original and its warnings. Document your review."
                        ),
                    ),
                ],
            )
        )
    if src["lines"]:
        result.append(
            table(
                "原文行与候选值|Original lines and candidates",
                ["文本行|Line", "项目|Item", "原文片段|Excerpt", "候选|Candidate"],
                [
                    [
                        str(row["line"]),
                        label(TITLES[row["field"]]),
                        row["excerpt"],
                        label("待核|Check", "high")
                        if row["field"] in conflicts
                        else label("见收费区间|See periods")
                        if row["field"] == "bands"
                        else values.get(row["field"]),
                    ]
                    for row in src["lines"]
                ],
            )
        )
    if values.get("bands"):
        result.append(
            table(
                "识别的收费区间|Extracted charge periods",
                ["从|From", "至|Through", "每日费率|Rate per day"],
                [[d["first"], d["last"], d["rate"]] for d in values["bands"]],
            )
        )
    return result

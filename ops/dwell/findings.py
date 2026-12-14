# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Restrict invoice evidence to finance and auditors even on shared commercial assessments."""

from ..access import FINANCE
from ..boards.base import external, group, label, table
from ..models import Role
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
    return [detail(last), comparisons(last), rates, log], record(last)

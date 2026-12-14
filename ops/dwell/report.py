# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reproducible day sheets, allocation evidence and dispute history."""

from ..boards.base import cell, external, group, label, link, note, page, stamp, state, table
from ..boards.forms import pair
from ..money import formatted
from . import findings
from .billing import current_deadline
from .engine import METHODS, SIDES, STATES, today
from .observed import FMC_FIELDS
from .rates import EVENTS, FLOW, KINDS, REGIMES, SEGMENT, bands, timing

DAILY = {
    "charge": "计费|Charge",
    "free": "免费|Free",
    "exempt": "免计|Excluded",
    "closed": "休息|Closed",
    "outside": "不计|Outside",
}
HISTORY = {**STATES, "superseded": "已撤回|Superseded", "returned": "退回|Returned"}
INVOICE = {
    "invoice": "账单号|Invoice",
    "issued": "出账日|Issue date",
    "due": "到期日|Due date",
    "issue_by": "核验最迟出账日|Issue by",
    "dispute_by": "初始异议截止日|Initial filing deadline",
    **FMC_FIELDS,
    "inspection": "原票核对版|Invoice edition",
    "inspected_by": "原件经办|Checked by",
    "original_evidence": "原件核对凭据|Inspection evidence",
    "evidence": "账单依据|Evidence",
    "by": "登记人|Recorded by",
    "at": "登记时间|Recorded at",
}


def sheet(x):
    return table(
        "逐日核算|Day sheet",
        [
            "当地日期|Local date",
            "计时|Treatment",
            "档位|Tier",
            "每日费用|Daily charge",
            "免计依据|Exemption",
        ],
        [
            [v["date"], label(DAILY[v["status"]]), v["step"], v["rate"], v["reason"]]
            for v in x["days"]
        ],
    )


def parts(x):
    return table(
        "单票分摊|Allocation",
        ["单票|Job", "分摊依据|Basis", "金额|Amount", "币种|Currency"],
        [
            [cell(j["number"], f"/shipments/{j['job']}"), j["basis"], j["amount"], x["currency"]]
            for j in x["allocations"]
        ],
    )


def timeline(x):
    return group(
        "已发生费用|Actual charges" if x["actual"] else "按假设日期估算|Projected charges",
        [
            ("起算日|From", x["start"]),
            ("结束日|Through", x["end"]),
            ("时区|Time zone", x["zone"]),
            ("免费天数|Free days", x["free"]),
            ("免费起日|Free from", x["free_start"]),
            ("免费期末日|Free through", x["free_end"]),
            ("首个收费日|First chargeable", x["next_charge"]),
            ("末次收费|Last charged", x["last_charge"]),
            ("收费天数|Charge days", x["charge_days"]),
            ("原值|Gross", x["total"] + " " + x["currency"]),
            ("减免额|Reduction", x.get("reduction")),
            ("核对额|Net", x.get("net")),
            ("日历版本|Calendar version", f"{x['calendar']} · {x['calendar_revision']}"),
            *[(EVENTS[e["event"]], e["evidence"]) for e in x["events"].values()],
        ],
    )


def invoice(a, c, full):
    if not c or not c.invoice:
        return
    return group(
        "账单登记依据|Invoice record",
        [(v, c.invoice[k]) for k, v in INVOICE.items() if k in findings.posted(c.invoice, full)]
        + [("最新异议截止日|File through", current_deadline(c))]
        + [
            ("延期凭证|Extension", row["through"] + " · " + row["by"] + " · " + row["evidence"])
            for row in c.deadlines
            if full
        ],
    )


def identify(x):
    return group(
        "核定资料|Approved details",
        [
            ("箱号|Container", x["unit"]),
            (
                "提单|Bill of lading",
                ", ".join(filter(None, [x["mbl"], *(j["hbl"] for j in x["jobs"])])),
            ),
            ("作业地点|Location", x["location"]),
            ("进出口|Flow", label(FLOW[x["flow"]])),
            ("往来单位|Trading party", x["party"]),
            ("计费责任依据|Basis of liability", x["responsibility"]),
            ("费用|Type", label(KINDS[x["kind"]])),
            ("收付|Side", label(SIDES[x["side"]])),
            ("依据|Agreement", x["agreement"]),
            ("条款|Rule", x["rule"]),
            ("来源|Source", x["basis"]),
        ],
    )


def history(a, versions):
    return table(
        "复核记录|Review history",
        [
            "版本|Revision",
            "状态|State",
            "送审人|Submitted",
            "送审依据|Request",
            "复核人|Reviewer",
            "复核时间|Reviewed",
            "意见|Review",
            "原值|Gross",
            "减免|Relief",
            "净额|Net",
            "账单|Invoice",
        ],
        [
            [
                v.revision,
                state(v.state, HISTORY),
                v.requested.user.username,
                v.request,
                v.reviewer.user.username if v.reviewer_id else "",
                stamp(v.reviewed_at),
                v.review,
                *[formatted(n, a.currency) for n in (v.gross, v.reduction, v.net)],
                v.invoice.get("invoice"),
            ]
            for v in versions
        ],
    )


def cases(a, rows):
    return table(
        "异议与答复|Disputes",
        [
            "编号|Reference",
            "事由|Issue",
            "受理|Raised",
            "争议额|Disputed",
            "经办|By",
            "申请|Evidence",
            "答复期限|Reply by",
            "延期依据|Extensions",
            "实际答复|Answered",
            "减免|Relief",
            "答复凭据|Decision",
            "核实人|Verified by",
        ],
        [
            [
                d.reference,
                d.subject,
                d.raised,
                formatted(d.amount, a.currency),
                d.actor.user.username,
                d.evidence,
                d.reply_by,
                " · ".join(
                    t["previous"] + " → " + t["through"] + " " + t["by"] + " " + t["evidence"]
                    for t in d.extensions
                ),
                d.answered,
                formatted(d.reduction, a.currency) if d.reduction is not None else "",
                d.outcome,
                d.closed_by.user.username if d.closed_by_id else "",
            ]
            for d in rows
        ],
    )


def charges(a):
    return table(
        "账单分摊轨迹|Posted allocations",
        [
            "版本|Rev",
            "单票|Job",
            "费用|Charge",
            "账单|Invoice",
            "分摊额|Amount",
            "作废凭据|Void evidence",
        ],
        [
            [
                s.calculation.revision,
                external(s.shipment, "shipments"),
                external(s.charge, "charges") if s.charge else "",
                s.charge.invoice if s.charge else "",
                formatted(s.amount, a.currency),
                s.charge.void_reason if s.charge else "",
            ]
            for s in a.shares.select_related("charge", "calculation", "shipment").order_by(
                "-calculation__revision", "shipment_id"
            )
        ],
    )


def report(a, x, error, full):
    u = a.unit
    r = a.tariff
    versions = list(a.calculations.select_related("requested__user", "reviewer__user"))
    c = versions[0] if versions and a.state not in ("watch", "void") else None
    disputes = list(a.disputes.select_related("actor__user", "closed_by__user"))
    notes = []
    prints = []
    if error:
        notes.append(
            note(
                "请校对计费起止点、免计期及费用总额。|Review event dates, exclusions and totals.",
                "danger",
            )
        )
    if c:
        x = c.snapshot
        if a.state in ("review", "approved") and r.calendar.version != x["calendar_revision"]:
            notes.append(
                note(
                    "作业日历已变化，请退回重算。|Calendar changed. Recalculate before approval.",
                    "danger",
                )
            )
    if a.state == "watch":
        if not x and not error:
            notes.append(
                note(
                    "尚缺起算凭据，请补充合同约定的节点。|The starting event is missing. Supply the agreed evidence."
                )
            )
        elif x and not x["actual"]:
            notes.append(
                note(
                    "截至作业地今天的估算。结束日按今天假设，不能直接出账。|Estimate assumes completion today at the service location. Actual evidence is required."
                )
            )
    if a.state == "disputed":
        late = disputes[0].reply_by < today(a)
        notes.append(
            note(
                "答复已逾期，核销已暂停。|Reply overdue. Settlement on hold."
                if late
                else "等待异议答复，核销已暂停。|Disputed. Settlement on hold.",
                "danger",
            )
        )
        if c and current_deadline(c) and str(disputes[0].raised) > current_deadline(c):
            notes.append(
                note(
                    "申请收到日晚于记录的异议期限，需人工核对延期及实际申请日期。|Received after recorded deadline. Verify extensions and filing date.",
                    "danger",
                )
            )
    if a.regime != "contract":
        notes.append(
            note(
                "按已核实适用范围协助复核美国港区账单。请查验原件、资质、声明及实际送达日期。|US invoice review aid. Verify scope, originals, certifications and delivery dates."
            )
        )
    panels, latest = findings.sections(a, c) if full and a.regime != "contract" else ([], None)
    if full and a.regime != "contract" and a.state == "approved" and c and c.net:
        if not latest:
            notes.append(
                note(
                    "请按原票填报实际内容，缺项留空。核实差异后由另一位财务确认入账。|Record the invoice as received. Resolve discrepancies before independent posting."
                )
            )
        elif latest["held"]:
            notes.append(
                note(
                    "原票有待核项，已暂停入账。请核实下列差异及票载申请期限。|Posting held. Review the findings and stated filing deadline.",
                    "danger",
                )
            )
        else:
            notes.append(
                note(
                    "已按核定资料逐项对照。请由另一位财务查验原件、责任依据及声明。|Fields matched. A second reviewer must verify the original, liability and statements."
                )
            )
    if a.state == "posted":
        prints.append(
            dict(
                title=pair("用箱与堆存对账明细|Container fee reconciliation"),
                code=a.number + " · " + str(a.revision),
                sections=[identify(x), timeline(x), invoice(a, c, full), bands(r), sheet(x)],
                footer=pair(
                    "供对账使用。开票方以原始账单为准。|For reconciliation. Refer to the original issued invoice."
                ),
            )
        )
    details = [
        ("箱号|Unit", link(u, "sea-units", "code", u.number)),
        ("订舱|Booking", link(u.booking, "ocean-bookings")),
        ("集运|Consol", external(u.booking.consol, "consols")),
        ("费率|Tariff", link(r, SEGMENT, "agreement", r.rule)),
        ("方向|Flow", label(FLOW[r.flow])),
        ("作业地点|Location", r.location),
        ("费用|Type", label(KINDS[r.kind])),
        ("往来单位|Party", external(a.party, "customers", "name")),
        ("收付方向|Side", label(SIDES[a.side])),
        ("责任依据|Liability", a.responsibility),
        ("计价基准日|Pricing date", a.price_date),
        ("分摊|Allocation", label(METHODS[a.method])),
        ("核对规则|Regime", label(REGIMES[a.regime])),
        ("核对依据|Authority", a.authority),
    ]
    return page(
        group("用箱资料|Equipment", details),
        timeline(x) if x else None,
        parts(x) if x and "allocations" in x else None,
        *panels,
        invoice(a, c, full),
        cases(a, disputes) if disputes else None,
        charges(a) if versions else None,
        history(a, versions) if versions else None,
        timing(r),
        bands(r),
        table(
            "免计区间|Exclusions",
            ["从|From", "至|To", "凭据|Reason"],
            [[e["start"], e["end"], e["reason"]] for e in a.exclusions],
        )
        if a.exclusions
        else None,
        sheet(x) if x else None,
        notes=notes,
        metrics=[
            (
                "核定净额|Approved net"
                if c and c.state in ("approved", "posted")
                else "核对金额|Assessment",
                x.get("net", x["total"]) + " " + a.currency,
            ),
            ("计费日数|Billed days", x["charge_days"]),
            ("首个收费日|First chargeable", x["next_charge"]),
        ]
        if x
        else [],
        prints=prints,
        extra=dict(
            state=a.state,
            revision=a.revision,
            calculation=x,
            invoice=findings.posted(c.invoice, full) if c else {},
            inspection=latest,
            disputes=len(disputes),
        ),
    )

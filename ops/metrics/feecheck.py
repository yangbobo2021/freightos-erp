# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Delivered shipments, one row per job across currencies, with live AR and AP evidence."""

from ..access import FINANCE
from ..billing.feecheck import POLICY, assess, gaps
from ..models import Role, Stage
from .definitions import JOBS, Fact, Measure, Report, count, dim, extra, mean, rate
from .jobs import DATES, day, dimensions, job_links, jobs, timeline

SIDES = {
    "missing": "未录费用|No charge recorded",
    "stale": "依据失效|Basis out of date",
    "review": "待复核|Awaiting review",
    "estimated": "仅有预估|Estimated only",
    "mixed": "部分已开账|Partly billed",
    "posted": "已开账|Billed",
    "waived": "约定免收|Fee waived",
    "internal": "自营无外付|In-house",
    "direct": "客户直付供应商|Customer pays supplier directly",
    "combined": "其他单票合并计费|Billed on another shipment",
}
PHASES = {
    "both": "两侧待核|Both to check",
    "AR": "仅应收待核|Check AR only",
    "AP": "仅应付待核|Check AP only",
    "complete": "两侧已留痕|Both documented",
}


def values(ws, job, sides, missing, delivery, today):
    days = (today - delivery).days if delivery and delivery <= today and missing else None
    return dict(
        gaps=bool(missing),
        missing_ar="AR" in missing,
        missing_ap="AP" in missing,
        both_missing=len(missing) == 2,
        ready_pct=not missing,
        expenses_only="AR" in missing and sides["AP"].count > 0,
        estimates=any(s.estimates for s in sides.values()),
        explained=any(s.covered and not s.count for s in sides.values()),
        combined=any(s.state == "combined" for s in sides.values()),
        review=any(s.pending for s in sides.values()),
        stale=any(s.state == "stale" for s in sides.values()),
        blocked=job.stage == Stage.DELIVERED and any(s in POLICY[ws.fee_policy] for s in missing),
        closed_gap=job.stage == Stage.CLOSED and bool(missing),
        wait_days=days,
        over_week=days is not None and days > 7,
    )


def report_rows(ws, q):
    for batch in jobs(ws, q):
        checks = assess(ws, batch)
        dates = timeline(ws, [j.pk for j in batch])[0] if q.by != "deliver" else {}
        for j in batch:
            sides = checks[j.pk]
            missing = gaps(sides)
            delivery = j.cohort if q.by == "deliver" else dates[j.pk].get(Stage.DELIVERED)
            phase = "both" if len(missing) == 2 else missing[0] if missing else "complete"
            dims = dimensions(j)
            dims["fee_gap"] = dim(phase, PHASES[phase])
            attrs = job_links(j) + [
                extra("签收日|Delivery", delivery),
                extra("分单号|House reference", j.hbl),
            ]
            ref = [j.reference, j.hbl]
            for key, s in sides.items():
                dims[key.lower() + "_basis"] = dim(s.state, SIDES[s.state])
                attrs.append(extra(key + " 费用笔数|" + key + " charges", s.count))
                if b := s.basis:
                    attrs.append(
                        extra(
                            key + " 依据|" + key + " explanation",
                            b.number,
                            f"/shipments/{j.pk}?tab=charges",
                        )
                    )
                    ref.append(b.number)
                    if anchor := b.facts.get("source"):
                        attrs.append(
                            extra(
                                key + " 申请时关联账单|" + key + " bill at request",
                                anchor["number"],
                                f"/bills/{anchor['bill']}",
                            )
                        )
                        ref.extend([anchor["number"], anchor["job"], anchor["code"]])
            data = values(ws, j, sides, missing, delivery, q.today)
            yield Fact(
                day(j, q.by),
                j.number,
                f"/shipments/{j.pk}?tab=charges",
                dims,
                data,
                attrs,
                " · ".join(dict.fromkeys(filter(None, ref))),
            )


FEECHECK = Report(
    "feecheck",
    "签收后计费核对|Billing after delivery",
    "每票签收业务计一次，不分币种，含签收后结案。只查每侧有无有效费用或已复核的说明。计入预估和关联本票的期初往来，排除作废、代收代付。反映当前状态，金额与核销须另核。|Each delivered shipment counts once across currencies, even after closure. Checks for a charge or approved explanation on each side, including estimates and linked opening balances. Excludes voids and pass-throughs. Verify amounts and settlement separately.",
    {k: DATES[k] for k in ("deliver", "created", "depart", "arrive")},
    ("fee_gap", "ar_basis", "ap_basis", *JOBS),
    (
        Measure(
            "gaps",
            "计费待核票数|Jobs with billing gaps",
            note="任一侧无有效费用且缺已核准依据。两侧均缺只算一票。|Either side lacks both a charge and valid approval. Each shipment counts once.",
        ),
        Measure("missing_ar", "签收缺应收票数|Delivered jobs missing AR"),
        Measure("missing_ap", "签收缺应付票数|Delivered jobs missing AP"),
        rate(
            "ready_pct",
            "双侧留痕率|Share with both sides documented",
            "两侧均有费用或已核准依据的单票占比。未检查金额或核销。|Jobs with a charge or approved basis on both sides over all jobs. Amounts and settlement are separate.",
        ),
        count("jobs", "签收核对票数|Delivered jobs checked"),
        Measure("both_missing", "应收应付均缺票数|Jobs missing both AR and AP"),
        Measure("expenses_only", "有成本缺应收票数|Jobs with AP charges but no AR basis"),
        Measure("estimates", "含预估待开票数|Jobs with estimates still to bill"),
        Measure("explained", "计费例外已核准票数|Jobs with approved billing exceptions"),
        Measure("combined", "并票计费票数|Jobs billed on another shipment"),
        Measure(
            "review",
            "计费依据待复核票数|Jobs awaiting billing basis review",
            note="含已补录费用但申请尚未退回或撤回的单票。|Includes pending requests even if charges were subsequently added.",
        ),
        Measure("stale", "计费依据失效票数|Jobs with an out-of-date billing basis"),
        Measure(
            "blocked",
            "缺费限制结案票数|Open jobs blocked by missing charges",
            note="按现行机构制度，仅查缺项限制。|Only the current office requirement for missing charges.",
        ),
        Measure("closed_gap", "已结案待核计费票数|Closed jobs with billing gaps"),
        mean(
            "wait_days",
            "缺费平均等待天数|Days since delivery for billing gaps",
            note="按当前待核票和有效签收日计算自然日。|Calendar days for jobs with a gap and a known delivery date.",
        ),
        Measure("over_week", "签收超七天待核计费票数|Billing gaps over seven days after delivery"),
    ),
    report_rows,
    "fee_gap",
    "gaps",
    commercial=True,
    roles=(*FINANCE, Role.AUDITOR),
)

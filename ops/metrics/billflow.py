# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Trace the current path from a freight milestone to a real AR posting, once per fee."""

from django.db.models import Exists, F, FilteredRelation, OuterRef, Q, Subquery
from django.utils import timezone

from ..carriage.models import CarrierEvent
from ..models import Charge, Milestone, Stage
from ..opening.models import OpeningBalance
from .charges import JOB_COLUMNS, job_ref
from .definitions import JOBS, Fact, Measure, Report, count, dim, distinct, extra, mean, rate
from .jobs import DATES, EVENTS, dimensions
from .profit import amount, tagged

PHASES = {
    "unassigned": "未制单|Not drafted",
    "draft": "已留草稿|In draft",
    "returned": "退回修改|Returned",
    "review": "待复核|In review",
    "issued": "已开未清|Issued and open",
    "paid": "已结清|Settled",
    "held": "有异议|Disputed",
    "adjusting": "更正待审|Credit pending",
}
WAIT = {
    0: ("today", "签收当日|Day of delivery"),
    3: ("d3", "1–3 天|1–3 days"),
    7: ("d7", "4–7 天|4–7 days"),
    14: ("d14", "8–14 天|8–14 days"),
    30: ("d30", "15–30 天|15–30 days"),
}


def window(days):
    if days is None:
        return dim(None)
    return next(
        (v for threshold, v in WAIT.items() if days <= threshold),
        ("long", "超过 30 天|Over 30 days"),
    )


def receivables(ws):
    return (
        Charge.objects.filter(
            workspace=ws,
            shipment__workspace=ws,
            direction="AR",
            pass_through=False,
        )
        # Use an anti-join. A nullable opening-balance join grossly understates
        # the number of live charges and can trigger repeated scans of postings.
        .exclude(Exists(OpeningBalance.objects.filter(charge_id=OuterRef("pk"))))
        .exclude(state="void")
        .exclude(shipment__stage=Stage.CANCELLED)
    )


def milestone(ws, stage):
    q = Milestone.objects.filter(workspace=ws, shipment_id=OuterRef("shipment_id"), stage=stage)
    return Subquery(q.order_by("occurred_on", "pk").values("occurred_on")[:1])


def source(ws, q):
    fees = receivables(ws)
    if not q.money.sheet:
        fees = fees.filter(currency=q.money.target)
    # Each charge can have a single reserved edition and a single original invoice entry.
    # Joining all bill versions, credits or payments would multiply the estimate.
    # Only the event that completed an actual last-mile handover qualifies.
    # One earlier emailed receipt and a subsequent manual handover is a different cohort.
    last = CarrierEvent.objects.filter(
        workspace=ws,
        order__workspace=ws,
        order__shipment_id=OuterRef("shipment_id"),
        order__purpose="last",
        order__state="done",
        action="receive",
        state="done",
        proof__workspace=ws,
    ).order_by("-pk")
    fees = fees.annotate(
        proof_order=Subquery(last.values("order_id")[:1]),
        proof_number=Subquery(last.values("order__number")[:1]),
        reserved=FilteredRelation(
            "bill_lines", condition=Q(bill_lines__reserved=True, bill_lines__workspace=ws)
        ),
        posted=FilteredRelation(
            "postings",
            condition=Q(
                postings__event="invoice", postings__key="original", postings__workspace=ws
            ),
        ),
        delivery=milestone(ws, Stage.DELIVERED),
    ).annotate(
        proposed=F("reserved__amount"),
        bill_id=F("reserved__bill_id"),
        bill_number=F("reserved__bill__number"),
        bill_state=F("reserved__bill__state"),
        edition=F("reserved__edition"),
        run_id=F("reserved__bill__run_id"),
        run_number=F("reserved__bill__run__number"),
        preparer=F("reserved__bill__preparer_id"),
        preparer_name=F("reserved__bill__preparer__user__username"),
        reviewer=F("reserved__bill__reviewer_id"),
        reviewer_name=F("reserved__bill__reviewer__user__username"),
        approved_at=F("reserved__bill__approved_at"),
        submitted_at=F("reserved__bill__submitted_at"),
        issue_day=F("posted__effective_on"),
        inferred=F("posted__inferred"),
        logged_at=F("posted__created_at"),
        operator=F("posted__actor_id"),
    )
    if q.by == "created":
        by = "created_at"
    elif q.by == "issued":
        by = "issue_day"
    elif q.by == "run":
        fees = fees.annotate(cohort=F("reserved__bill__run__issue_on"))
        by = "cohort"
    elif q.by == "deliver":
        by = "delivery"
    else:
        fees = fees.annotate(cohort=milestone(ws, EVENTS[q.by]))
        by = "cohort"
    fields = (
        "pk",
        "version",
        "number",
        "shipment_id",
        "item",
        "party",
        "currency",
        "amount",
        "state",
        "invoice",
        "created_at",
        *JOB_COLUMNS,
        "shipment__reference",
        "shipment__hbl",
        "delivery",
        "proof_order",
        "proof_number",
        "proposed",
        "bill_id",
        "bill_number",
        "bill_state",
        "edition",
        "run_id",
        "run_number",
        "preparer",
        "preparer_name",
        "reviewer",
        "reviewer_name",
        "approved_at",
        "submitted_at",
        "issue_day",
        "inferred",
        "logged_at",
        "operator",
        by,
    )
    return (
        fees.filter(**q.window(by, by == "created_at"))
        .order_by("-" + by, "-pk")
        .values_list(*dict.fromkeys(fields), named=True)
        .iterator(chunk_size=600)
    )


def stage(c):
    if c.state == "estimated":
        return c.bill_state or "unassigned"
    if c.bill_state in ("held", "adjusting"):
        return c.bill_state
    return "paid" if c.state == "paid" else "issued"


def dates(c, by):
    # Old balances reconstructed by the ledger migration have no real posting timestamp.
    # Bill approval can still prove when a historical reviewed bill was posted.
    logged = c.approved_at if c.bill_id else c.logged_at if c.operator else None
    recorded = timezone.localdate(logged) if logged else None
    if by == "created":
        cohort = timezone.localdate(c.created_at)
    elif by == "issued":
        cohort = c.issue_day
    elif by == "deliver":
        cohort = c.delivery
    else:
        cohort = c.cohort
    return cohort, recorded


def report_rows(ws, q):
    for c in source(ws, q):
        job = job_ref(c)
        phase = stage(c)
        pending = c.state == "estimated"
        delivered = c.delivery and c.delivery <= q.today
        waits = pending and bool(delivered)
        days = (q.today - c.delivery).days if waits else None
        at, recorded = dates(c, q.by)
        issued = c.issue_day if not c.inferred else None
        gross = q.money.amount(c.amount, c.currency)
        proposed = q.money.amount(c.proposed, c.currency) if pending and c.bill_id else None
        data = dict(
            gross=gross,
            jobs=(job.pk,),
            bills=(c.bill_id,) if c.bill_id else None,
            unbilled_jobs=(job.pk,) if waits else None,
            submitted_bills=(c.bill_id,) if phase == "review" else None,
            pending=waits,
            unbilled=gross if waits else 0,
            proof_pending=gross if waits and c.proof_order else 0,
            proposed=proposed,
            wait_days=days,
            delivered_AR=gross if delivered else 0,
            billed_AR=gross if delivered and not pending else 0,
            billed_pct=not pending if delivered else None,
            missing_day=not pending and (not issued or not recorded),
            over_week=gross if waits and days > 7 else 0,
        )
        for key in ("unassigned", "draft", "review", "returned"):
            data[key] = gross if waits and key == phase else 0
        if delivered and not pending:
            if issued:
                data["before"] = issued < c.delivery
                data["to_issue"] = max(0, (issued - c.delivery).days)
            if recorded:
                data["to_record"] = max(0, (recorded - c.delivery).days)
        if issued and recorded and not pending:
            data["entry_delay"] = (recorded - issued).days
        if c.submitted_at and phase == "review" and timezone.localdate(c.submitted_at) <= q.today:
            data["review_days"] = (q.today - timezone.localdate(c.submitted_at)).days
        dims = dict(
            **dimensions(job),
            job=dim(job.pk, job.number),
            party=dim(c.party),
            item=dim(c.item),
            currency=dim(c.currency),
            billing_phase=dim(phase, PHASES[phase]),
            wait_bucket=window(days),
            bill_run=dim(c.run_id, c.run_number),
            preparer=dim(c.preparer, c.preparer_name),
            reviewer=dim(c.reviewer, c.reviewer_name),
        )
        attrs = [
            extra("单票|Shipment", job.number, f"/shipments/{job.pk}?tab=charges"),
            extra("原币含税|Gross in source currency", tagged(c.currency, c.amount)),
            extra("预估录入日|Charge created", timezone.localdate(c.created_at)),
        ]
        if c.delivery:
            attrs.append(extra("签收日|Delivered", c.delivery))
            if c.proof_order:
                attrs.append(
                    extra(
                        "回单签妥委托|Order completed by receipt",
                        c.proof_number,
                        f"/work/carrier-orders/{c.proof_order}",
                    )
                )
        if c.shipment__hbl:
            attrs.append(extra("分单号|House reference", c.shipment__hbl))
        if c.bill_id:
            attrs.append(
                extra(
                    "业务账单|Freight bill",
                    f"{c.bill_number} · V{c.edition}",
                    f"/bills/{c.bill_id}",
                )
            )
        if c.run_id:
            attrs.append(extra("制单批次|Billing run", c.run_number, f"/bill-runs/{c.run_id}"))
        if pending and c.bill_id:
            attrs.append(extra("待审或拟开金额|Proposed gross", tagged(c.currency, c.proposed)))
        if c.submitted_at:
            attrs.append(extra("本版送审日|Submitted", timezone.localdate(c.submitted_at)))
        if c.invoice:
            attrs.append(extra("对外编号|Invoice reference", c.invoice))
        if c.issue_day:
            attrs.append(
                extra("推定开账日|Inferred issue" if c.inferred else "开账日|Issued", c.issue_day)
            )
        if recorded:
            attrs.append(extra("实际登记日|Recorded", recorded))
        ref = " · ".join(
            dict.fromkeys(
                filter(None, (c.invoice, c.bill_number, c.shipment__hbl, c.shipment__reference))
            )
        )
        yield Fact(at, c.number, f"/charges/{c.pk}", dims, data, attrs, ref, source=c)


BILLFLOW = Report(
    "billflow",
    "签收与应收开立|Delivery to billing",
    "每笔有效单票应收计一次。按选定日期找费用，签收后待开金额按当前预估，已开金额按当前有效含税数。排除期初、代收和作废，不代表期末余额。|One live AR charge per row. Pending amounts use estimates and issued amounts use current gross, excluding openings, pass-throughs and voids. These are current states for the selected dates.",
    {
        **{k: DATES[k] for k in ("deliver", "arrive", "depart")},
        "created": "预估录入日|Charge created",
        "run": "批次制单日|Billing run date",
        "issued": "开账日|Issued",
    },
    (
        "billing_phase",
        "wait_bucket",
        "party",
        "item",
        "currency",
        "job",
        "bill_run",
        "preparer",
        "reviewer",
        *JOBS,
    ),
    (
        amount(
            "unbilled",
            "签收待开金额|Delivered unbilled AR",
            "仅签收后尚未登记应收的有效预估。|Current estimates still unposted after delivery.",
        ),
        distinct(
            "unbilled_jobs",
            "签收待开票数|Delivered jobs awaiting billing",
            "按单票去重，同一票可能涉及不同办理进度。|Distinct shipments. A job may have charges in multiple phases.",
        ),
        mean(
            "wait_days",
            "待开等待天数|Days awaiting billing",
            note="仅按已签收待开费用，取签收日至今天的自然日。|Calendar days since delivery per unbilled delivered charge.",
        ),
        rate(
            "billed_pct",
            "签收应收开立率|Billing rate after delivery",
            "已开费用笔数除以已签收的有效应收费用笔数。|Issued charges divided by all live receivable charges on delivered jobs.",
        ),
        amount(
            "gross",
            "当前应收含预估|Current gross AR including estimates",
            "每笔取有效开账金额或尚未开账的预估，含税且不扣除收款。|Live invoices or unposted estimates, gross of tax and before payments.",
        ),
        count("lines", "应收费用笔数|Receivable charge count"),
        distinct("jobs", "涉及单票数|Related shipments"),
        distinct(
            "bills",
            "关联账单数|Linked bills",
            "仅统计已有内部账单的费用。|Includes linked internal bills only.",
        ),
        Measure("pending", "签收待开笔数|Delivered unbilled lines"),
        amount(
            "proof_pending",
            "回单签妥待开金额|Unbilled AR after delivery by receipt",
            "签收待开金额中，通过承运来件实收凭单完成末端签收的应收预估。每笔费用只计一次，不另行相加。|Subset of unbilled AR on jobs whose final delivery was completed by a receipt from a carrier notice. Each charge counts once.",
        ),
        amount("unassigned", "签收未制单金额|Delivered AR without drafts"),
        amount("draft", "签收草稿金额|Delivered AR in draft"),
        amount("review", "签收待复核金额|Delivered AR in review"),
        amount("returned", "签收退回金额|Delivered AR returned"),
        amount("over_week", "签收超过七天待开金额|AR unbilled over seven days after delivery"),
        amount(
            "proposed",
            "未开账拟开金额|Proposed unposted gross",
            "草稿、退回与送审中的账单行拟开金额，不与原预估相加。|Current draft, returned or submitted amounts. Do not add to estimates.",
            True,
        ),
        amount("delivered_AR", "签收应收合计|Gross AR on delivered jobs"),
        amount("billed_AR", "签收已开金额|Billed AR on delivered jobs"),
        distinct("submitted_bills", "待复核账单数|Bills awaiting review"),
        mean(
            "review_days",
            "待复核天数|Days in review",
            note="按待复核费用行计算，自本版送审日至今。|Per charge from submission of the current edition to today.",
        ),
        Measure("before", "签收前开账笔数|Charges billed before delivery"),
        mean(
            "to_issue",
            "签收至开账天数|Delivery to issue days",
            note="按有效开账日计算，签收前开账计零天，排除推定日期。|Per charge using documented issue date. Early billing counts as zero. Inferred dates excluded.",
        ),
        mean(
            "to_record",
            "签收至登记天数|Delivery to posting days",
            note="签收日至系统实际登记日，提前登记计零天。|Per charge to actual system posting. Earlier postings count as zero.",
        ),
        mean(
            "entry_delay",
            "开账至登记天数|Issue to posting days",
            note="有明确开账及实际登记日期的应收行。|Charges with documented issue and recording dates.",
        ),
        Measure("missing_day", "开账或登记日待核实笔数|Unverified billing dates"),
    ),
    report_rows,
    "billing_phase",
    "unbilled",
    commercial=True,
    financial=True,
)

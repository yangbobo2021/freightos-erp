# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One proposal version per row, including unsuccessful and never-applied suggestions."""

from datetime import date

from django.db.models import Exists, OuterRef, Subquery
from django.utils import timezone

from ..access import LEADS
from ..decisions.prebill.outcome import attributed
from ..decisions.results import decision
from ..milestones import converted_arrival
from ..models import Brief, Charge, DecisionReview, Role, Stage
from .definitions import Fact, Measure, Report, count, dim, extra, mean, rate, who
from .desk import hours

READERS = (*LEADS, Role.AUDITOR)
DECISIONS = {
    "reference": "仅供核对|Reference only",
    "review": "待确认|Pending",
    "adopted": "按推荐执行|Adopted",
    "override": "人工改选|Alternative chosen",
    "declined": "未采纳|Declined",
    "withdrawn": "已撤回|Withdrawn",
    "superseded": "已修订|Revised",
    "unknown": "未识别|Unclassified",
}
VERDICTS = {
    "aligned": "达到预期|Met expectations",
    "partial": "部分达到|Partly met",
    "missed": "未达预期|Missed expectations",
    "unknown": "尚难判断|Inconclusive",
}
REASONS = {
    "timing": "时效|Timing",
    "input": "原始资料|Input",
    "cost": "成本|Cost",
    "payment": "收付|Settlement",
    "scope": "服务范围|Scope",
    "capacity": "舱位|Capacity",
    "price": "报价|Price",
    "service": "履约|Service",
    "documents": "单证|Documents",
    "other": "其他|Other",
}
STRATEGIES = {
    "cost": "成本优先|Cost",
    "speed": "时效优先|Speed",
    "balanced": "均衡|Balanced",
    "reliability": "可靠性|Reliability",
}
FEEDBACK = {"useful": "有效|Useful", "change": "待改进|Needs work"}


def observations(ws, q):
    field = {"created": "created_at", "selected": "selected_at", "rated": "settled_at"}[q.by]
    latest = DecisionReview.objects.filter(workspace=ws, plan=OuterRef("pk")).order_by("-pk")
    charges = Charge.objects.filter(workspace=ws, shipment=OuterRef("quote__shipment__pk")).exclude(
        state="void"
    )
    rows = (
        Brief.objects.filter(workspace=ws, **q.window(field, True))
        .select_related(
            "bill",
            "run",
            "payout",
            "collection",
            "actor__user",
            "selected_by__user",
            "quote__shipment",
            "quote__publication",
            "task",
            "shipment",
            "customer",
            "enquiry",
        )
        .defer(
            "instruction",
            "inputs",
            "enquiry__original",
            "enquiry__body",
            "quote__publication__presentation",
        )
        .annotate(
            prepared_postings=attributed(ws),
            verdict=Subquery(latest.values("verdict")[:1]),
            factor=Subquery(latest.values("reason")[:1]),
            arrived=converted_arrival(ws),
            charged=Exists(charges),
            unsettled=Exists(charges.exclude(state="paid")),
        )
        .order_by("-" + field, "-pk")
    )
    if q.by == "rated":
        rows = rows.exclude(outcome="")
    for row in rows.iterator(chunk_size=150):
        yield observation(row, timezone.localdate(getattr(row, field)))


def observation(row, day):
    result = decision(row)
    facts = row.brief.get("facts", {})
    firm = row.customer
    source = facts.get("origin")
    dest = facts.get("destination")
    strategy = (row.brief.get("objective") or {}).get("strategy")
    applied = row.state == "done"
    quote = row.quote
    linked = getattr(quote, "shipment", None)
    job = linked or row.shipment
    task = row.task
    issued = getattr(quote, "publication", None)
    is_sale = applied and bool(quote)
    won = is_sale and quote.state == "won" and bool(quote.accepted_at and linked)
    active = won and linked.stage != Stage.CANCELLED
    chargeable = active and row.charged
    requested = quote.timing.get("requested") if is_sale else None
    delay = (
        (row.arrived - date.fromisoformat(requested)).days
        if active and row.arrived and requested
        else None
    )
    has_task = applied and bool(task)
    done = has_task and bool(task.completed_at)
    candidate = any(
        x.get("recommended") and not x.get("task") for x in row.brief.get("actions", [])
    )
    picked = result == "adopted"
    labels = {
        "kind": dim(
            row.kind,
            {
                "quote": "委托研判|Enquiry",
                "bill": "账单研判|Bill review",
                "prebill": "签收制单|Delivered AR preparation",
                "job": "运输跟进|Job follow-up",
            }.get(row.kind, row.kind),
        ),
        "selection": dim(result, DECISIONS.get(result)),
        "feedback": dim(row.outcome, FEEDBACK.get(row.outcome)),
        "assessment": dim(row.verdict, VERDICTS.get(row.verdict)),
        "factor": dim(row.factor, REASONS.get(row.factor)),
        "strategy": dim(strategy, STRATEGIES.get(strategy)),
        "owner": who(row.actor),
        "reviewer": who(row.selected_by),
        "customer": dim(row.customer_id, firm.name if firm else None),
        "lane": dim(source + "-" + dest, source + " → " + dest) if source and dest else dim(None),
        "mode": dim(facts.get("mode")),
        "direction": dim(facts.get("direction")),
        "category": dim(facts.get("category")),
        "carrier": dim(quote.carrier if quote else None),
        "engine": dim(row.brief.get("engine")),
    }
    values = dict(
        preparations=row.kind == "prebill",
        prepared_lines=row.run.lines_count if row.run_id else None,
        original_postings=(row.prepared_postings or 0) if row.run_id else None,
        posted_share=(row.prepared_postings or 0) if row.run_id else None,
        finance_reviews=bool(row.bill_id),
        collections=bool(applied and row.collection_id),
        promises=bool(applied and row.collection_id and row.collection.kind == "promise"),
        payouts=bool(applied and row.payout_id),
        cleared=bool(
            applied
            and row.payout_id
            and row.payout.state in ("approved", "posted", "partial", "reversed")
        ),
        disbursed=bool(applied and row.payout_id and row.payout.state == "posted"),
        returned=bool(applied and row.payout_id and row.payout.state in ("partial", "reversed")),
        proposed=candidate,
        waiting=result == "review",
        applied=applied,
        picked=picked,
        adoption=picked
        if candidate and result in ("adopted", "override", "declined", "withdrawn")
        else None,
        overridden=result == "override",
        declined=result == "declined",
        withdrawn=result == "withdrawn",
        revised=result == "superseded",
        useful=row.outcome == "useful" if applied and row.outcome else None,
        reviewed=bool(row.verdict),
        met=row.verdict == "aligned" if row.verdict and row.verdict != "unknown" else None,
        offers=is_sale,
        won=won,
        conversion=won if is_sale else None,
        declined_quote=bool(is_sale and issued and issued.status == "declined"),
        amendments=bool(is_sale and issued and issued.status == "change"),
        cancelled=bool(won and not active),
        on_time=delay <= 0 if delay is not None else None,
        late=delay is not None and delay > 0,
        late_days=delay if delay is not None and delay > 0 else None,
        settled=not row.unsettled if chargeable else None,
        open_balance=bool(chargeable and row.unsettled),
        tasks=has_task,
        completed=done,
        completion=done if has_task else None,
        timely=timezone.localdate(task.completed_at) <= task.due_on
        if done and task.due_on
        else None,
        hours=hours(row.created_at, row.selected_at),
    )
    details = [extra("方案标题|Plan", row.title)]
    refs = []
    for obj, title, path in [
        (row.bill, "账单|Bill", "bills"),
        (row.run, "制单批次|Billing run", "bill-runs"),
        (row.payout, "付款申请|Payment request", "funds"),
        (row.enquiry, "委托|Enquiry", "inbox"),
        (quote, "本版报价|Quote", "quotes"),
        (task, "跟进任务|Task", "tasks"),
        (job, "单票|Shipment", "shipments"),
    ]:
        if obj:
            refs.append(obj.number)
            details.append(extra(title, obj.number, f"/{path}/{obj.pk}"))
    if row.collection_id:
        from ..decisions.billplans import collection_path

        details.append(
            extra("应收跟进|Collections", row.collection.number, collection_path(row.bill))
        )
        refs.append(row.collection.number)
    if requested:
        details.append(extra("客户要求到达|Requested arrival", requested))
    if active and row.arrived:
        details.append(extra("实际到达|Actual arrival", row.arrived))
    if row.rationale:
        details.append(extra("选择或修订理由|Decision or revision reason", row.rationale))
    if row.feedback:
        details.append(extra("经办反馈或撤回说明|Feedback or withdrawal reason", row.feedback))
    return Fact(day, row.number, f"/studio/{row.pk}", labels, values, details, " · ".join(refs))


EFFECTIVENESS = Report(
    "advice",
    "建议成效|Decision outcomes",
    "逐版统计智能方案。采纳、经办反馈、主管最近一次复盘和当前履约分别核算。转化、到达与结算仅跟踪本版生成的报价，不推断因果。|Counts plan versions. Adoption, staff feedback, latest assessment and live performance are separate. Conversion, arrival and settlement follow only this version’s quote. No causal attribution.",
    {"created": "提出日|Proposed", "selected": "处理日|Decision", "rated": "经办评价日|Feedback"},
    (
        "selection",
        "kind",
        "strategy",
        "feedback",
        "assessment",
        "factor",
        "owner",
        "reviewer",
        "customer",
        "mode",
        "direction",
        "category",
        "lane",
        "carrier",
        "engine",
    ),
    (
        count("plans", "方案数|Plans"),
        Measure("preparations", "签收制单方案数|Delivered AR proposals"),
        Measure(
            "prepared_lines",
            "建议制单原始行数|Original lines drafted from advice",
            note="按确认后生成的第一版草稿行计。|First draft lines created on confirmation.",
        ),
        Measure(
            "original_postings",
            "建议制单已入账行数|Advice lines posted",
            note="仅统计仍由原账单持有并已实际入账的原始行。|Original lines still attached to their original bill and posted.",
        ),
        Measure(
            "posted_share",
            "建议制单入账率|Advice line posting rate",
            "%",
            mode="ratio",
            places=2,
            base="prepared_lines",
            note="原账单中仍有效且已入账的原始行除以初次草稿行数。排除暂留、新增和另开行。|Live original lines posted on their original bills divided by first draft lines. Deferrals, additions and replacements are excluded.",
        ),
        Measure("finance_reviews", "账单研判|Bill proposals"),
        Measure("collections", "应收跟进|AR actions"),
        Measure("promises", "登记付款承诺|Promises recorded"),
        Measure("payouts", "付款申请|Payment requests"),
        Measure("cleared", "已批未撤申请|Approved requests retained"),
        Measure("disbursed", "已付款且未冲回|Payments posted, no reversals"),
        Measure("returned", "含冲回付款|Reversed in part or full"),
        Measure("proposed", "有推荐|Recommendations"),
        Measure("applied", "已执行（不含撤回）|Applied, not withdrawn"),
        rate(
            "adoption",
            "原建议采纳率|Adoption rate",
            "有明确推荐且已处理的版本中按推荐执行并保留的比例。分母含改选、未采纳及撤回，不含待确认、被修订版本。|Retained recommendations among decided suggestions, including overrides, declines and withdrawals. Excludes pending and superseded versions.",
        ),
        Measure("picked", "按推荐执行|Recommendation used"),
        Measure("overridden", "人工改选|Overrides"),
        Measure("declined", "未采纳|Declines"),
        Measure("waiting", "待确认|Pending"),
        Measure("revised", "已修订|Revisions"),
        Measure("withdrawn", "已撤回|Withdrawals"),
        rate(
            "useful",
            "经办认可率|Useful feedback",
            "仅含已执行且有经办反馈的方案。|Applied plans with feedback only.",
        ),
        Measure("reviewed", "主管已复盘|Assessed"),
        rate(
            "met",
            "主管评为达到预期|Met expectations",
            "最近一次复盘给出明确结论的方案中，评价为达到预期的占比。|Latest conclusive assessments only. Partial outcomes count as below target.",
        ),
        Measure("offers", "生成报价|Quotes"),
        Measure("won", "成交报价|Converted quotes"),
        rate(
            "conversion",
            "转化率|Conversion",
            "本版生成且未撤回执行的报价中，客户同意且转单的比例。|Converted quotes among applied plans that created a quote.",
        ),
        Measure("declined_quote", "客户拒绝|Declined by customer"),
        Measure("amendments", "要求改价|Repricing requests"),
        Measure("cancelled", "成交后取消|Cancelled after conversion"),
        rate(
            "on_time",
            "按要求到达|On-time arrival",
            "仅含有客户要求日和实际到达记录的未取消成交单票。|Non-cancelled conversions with requested and actual arrival dates.",
        ),
        Measure("late", "到达晚于要求|Late arrivals"),
        mean("late_days", "平均迟到天数|Days late"),
        rate(
            "settled",
            "费用结清率|Fully settled",
            "有有效费用的未取消成交票中，全部开账结清的比例。含代收代付。|Converted, uncancelled jobs with charges, including pass-through. All active charges must be settled.",
        ),
        Measure("open_balance", "含预估或未清|Jobs with open amounts or estimates"),
        Measure("tasks", "创建跟进|Tasks opened"),
        Measure("completed", "已办结|Completed tasks"),
        rate(
            "completion",
            "任务办结率|Task completion",
            "未撤回的任务中已办结的比例，办结不保证问题消除。|Applied tasks only. Completion does not establish resolution.",
        ),
        rate(
            "timely",
            "任务按期率|Timely completion",
            "按当前期限核对已办结任务。|Completed tasks measured against their latest due dates.",
        ),
        mean("hours", "平均处理用时|Time to decision", "h"),
    ),
    observations,
    "kind",
    "adoption",
    commercial=True,
    roles=READERS,
)

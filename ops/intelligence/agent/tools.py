# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One dispatcher for offline operation and validated model proposals."""

from rest_framework.exceptions import PermissionDenied

from ...questions import worklist
from . import briefing, calendar, enquiries, knowledge, planning, records
from .intent import OBJECT, REFERENCE

BASIC = {
    "get_me": briefing.identity,
    "get_business_calendar": briefing.calendar,
    "get_work_context": briefing.work_context,
}
BUSINESS = {"search_shipments", "get_shipment_details", "get_customer_profile", "analyze_profit"}


def clarify(q, reason):
    if reason == "date":
        return briefing.clarify(q)
    if reason == "missing":
        return q.result(
            q.t(
                "先指定要调整的计划范围，再确认哪天无法到岗。没有登记请假。",
                "First choose a planning period, then specify the day off. No leave was recorded.",
            ),
            q.t("核对安排", "Check plan"),
            options=[q.t("安排我未来三天的工作", "Plan my work for the next three days")],
        )
    return q.result(
        q.t(
            "目前无法完整核对这些工作条件，未扩大查询。请确认日期、本人或团队范围及事项类型。",
            "The requested filters cannot be verified in full. Specify the dates, personal or team scope and item type.",
        ),
        q.t("核对工作范围", "Check work scope"),
        scope=q.prior or None,
    )


def execute(ctx, q, request):
    tool = request.tool
    if tool not in ctx.tools:
        raise PermissionDenied()
    if request.problem:
        return clarify(q, request.problem)
    if tool in BASIC:
        return BASIC[tool](ctx, q)
    if (
        tool in BUSINESS
        or tool == "get_exceptions"
        and (
            OBJECT.search(calendar.words(q.text))
            or REFERENCE.search(calendar.words(q.text))
            or records.chosen(ctx, "shipments")
            and not request.personal_only
        )
    ):
        return records.read(ctx, q, tool)
    if tool == knowledge.EXPLAIN:
        return knowledge.explain(ctx, q, ctx.terms)
    if tool == "get_enquiries":
        return enquiries.read(ctx, q)
    if tool == "prepare_action":
        if records.chosen(ctx, "tasks") or records.TASK.search(calendar.words(q.text)):
            return records.prepare(ctx, q)
        if not ctx.plan or ctx.plan.get("team"):
            return records.missing(q)
        reply = planning.read(ctx, q, ctx.plan)
        proof = reply["proof"]
        proof["schedule"]["preparing"] = True
        proof["notes"].insert(
            0,
            q.t(
                "请先选一项核对负责人和交接凭据。跟进任务可准备交接草稿，业务提醒请回到源记录办理。",
                "Review one assignment and its evidence. Prepare a draft for a task or open the source for a reminder.",
            ),
        )
        return reply
    if request.personal and request.personal.choice and not ctx.plan and ctx.order == "priority":
        return worklist.read(q, request.personal.choice, mode="local")
    try:
        plan = planning.terms(ctx, q, request)
    except calendar.Unclear:
        return briefing.clarify(q)
    return planning.read(ctx, q, plan)

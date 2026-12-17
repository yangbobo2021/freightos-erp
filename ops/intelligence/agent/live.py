# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Bindings for live reads. Reuse the original query validators and domain projections."""

from copy import copy
from dataclasses import replace

from ...foundation.roles import STAFF
from ...questions import router
from ...questions.context import Question
from . import calendar, enquiries, intent, knowledge, records, responsibility, rfq_terms, tools

RFQ_READS = {
    "compare_bids": "核对一份询价全部供应商回价、交期、有效性和含附加费成本差。Compare all supplier bids on one RFQ.",
    "get_enquiry_status": "当前或指定询价的状态、原因、缺项和下一步。Recheck one RFQ.",
    "get_missing_details": "一份询价缺失信息和给客户的补充问题。Clarification draft for one RFQ.",
}
SCOPE_READS = {
    "read_report": "只读业务报表、账单与经营指标。Business report, registers or bill.",
    "adjust_view": "调整筛选、排序、表格或准备可编辑表单。Adjust filters, table or form only.",
}
NAMES = {
    "open_view": "打开业务视图|Open business view",
    responsibility.TOOL: "当前责任与交接|Current ownership",
    "compare_bids": "供应商回价比选|Supplier comparison",
    "get_enquiry_status": "核实询价现状|Enquiry status",
    "get_missing_details": "缺项与补件|Missing details",
    "read_report": "业务报表|Business report",
    "adjust_view": "调整视图|Adjust view",
}


def available(ctx):
    reads = {k: v for k, v in ctx.tools.items() if k != knowledge.EXPLAIN}
    if knowledge.ENQUIRIES in ctx.tools:
        reads["get_enquiries"] = (
            "客户询价列表、按条件统计和分析。Use get_enquiry_status for one record."
        )
        reads["get_enquiry_status"] = RFQ_READS["get_enquiry_status"]
        reads["get_missing_details"] = RFQ_READS["get_missing_details"]
    for path in ctx.catalog.paths.values():
        if path.observation in RFQ_READS:
            reads[path.observation] = RFQ_READS[path.observation]
    reads.update(SCOPE_READS)
    if ctx.req.member.role in STAFF:
        reads[responsibility.TOOL] = responsibility.DESCRIPTION
    return reads


def disclosure(reading):
    """A capability's result contract, never its text, amounts, dates or parties."""
    if reading["tool"] == responsibility.TOOL:
        return dict(
            tool=responsibility.TOOL, mode="read-only", visible_to_user=responsibility.FIELDS
        )
    if reading["tool"] != "compare_bids":
        return {}
    timing = reading.get("delivery")
    return {
        "tool": reading["tool"],
        "mode": "read only, no quotes modified",
        "delivery": timing
        if timing
        in {
            "all_projected_on_time",
            "some_projected_late",
            "none_projected_on_time",
            "deadline_not_specified",
            "some_arrivals_not_verifiable",
        }
        else "unknown",
        "visible_to_user": [
            "Names, eligibility and estimated arrival per supplier. Estimates are not commitments.",
            "Deadline test when specified. Missing deadlines are stated.",
            "Total purchase costs including surcharges, grouped by service and currency.",
            "For a cost-speed trade-off the ERP names the earliest and cheapest options and shows the exact days saved and cost premium.",
        ],
    }


def enquiry(ctx, q, name):
    raw = calendar.words(q.text)
    codes = set(rfq_terms.REFERENCE.findall(raw))
    selected = records.chosen(ctx, "inbox")
    if (
        name == "get_enquiry_status"
        and not codes
        and not ctx.view.get("selected")
        and ctx.carry
        and ctx.view.get("route", "").rstrip("/") == "/rfqs"
    ):
        return responsibility.read(ctx, q, q.text)
    lookup = {}
    if len(codes) == 1:
        lookup["number__iexact"] = next(iter(codes))
    elif not codes and len(selected) == 1:
        lookup["pk"] = selected[0]
    elif (
        not codes
        and ctx.carry
        and not ctx.view.get("selected")
        and q.prior.get("rfq", {}).get("id")
    ):
        lookup["pk"] = q.prior["rfq"]["id"]
    if not lookup:
        return None
    focus = {
        "get_enquiry_status": "status",
        "compare_bids": "bids",
        "get_missing_details": "clarify",
    }[name]
    ctx.business = knowledge.Reading(raw, current=True)
    return enquiries.single(ctx, q, raw, lookup, focus=focus)


def read(parent, q, name, text, *, editable=False):
    # The model can refer to an original passage, never rewrite it to change
    # ownership, filters, the selected object or a financial amount.
    sub = Question(q.req, text, q.en)
    ctx = copy(parent)
    ctx.intent = ctx.business = ctx.draft = None
    if name in tools.BASIC:
        return tools.BASIC[name](ctx, sub)
    if name == responsibility.TOOL:
        return responsibility.read(ctx, sub, text)
    if name in RFQ_READS:
        return enquiry(ctx, sub, name)
    if name == "adjust_view":
        return parent.adjust(text, editable)
    if name == "read_report":
        return router.ask(q.req, text, router.shipment_codes(text, q.en), q.en, False)
    if name in tools.BUSINESS:
        return records.read(ctx, sub, name)
    local = intent.identify(ctx, text)
    if name == "get_enquiries":
        if not ctx.business or ctx.business.abstract:
            return None
        if rfq_terms.CLAIM.search(ctx.business.query) and not editable:
            return None
        request = intent.Intent(name)
    elif name == "prepare_action":
        if not editable or not local or local.tool != name:
            return None
        request = local
    elif name in intent.PLANNERS:
        if local and local.tool in intent.PLANNERS:
            if name != local.tool and {name, local.tool} != {
                "get_my_tasks",
                "get_upcoming_deadlines",
            }:
                return None
            request = replace(local, tool=name)
        else:
            if name == "get_team_workload" or intent.problem(calendar.words(text)):
                return None
            request = intent.Intent(name, continuing=bool(ctx.plan))
    else:
        return None
    ctx.intent = request
    result = tools.execute(ctx, sub, request)
    if ctx.work_snapshot is not None:
        # Each subquery owns its evidence, even for two schedules in one turn.
        parent.checks.append(ctx.check_work)
    if ctx.draft:
        if not editable or parent.draft or enquiries.occupied(ctx):
            return None
        parent.draft = ctx.draft
    return result


def form(ctx, q, command):
    """A proposal and an independently bound View API action must agree.

    Nothing from a model can supply the target, field values, version or recipient.
    Keep the same business validators as manual entry and local assistance.
    """
    if ctx.draft or enquiries.occupied(ctx):
        return None
    bound = ctx.adjust(q.text, True)
    if bound:
        draft = (bound.get("interaction") or {}).get("draft") or {}
        return bound if draft.get("action") == command else None
    local = copy(ctx)
    local.draft = None
    identified = intent.identify(local, q.text)
    if not identified or identified.tool not in (knowledge.ENQUIRIES, "prepare_action"):
        return None
    result = tools.execute(local, q, identified)
    if not local.draft or local.draft["action"] != command:
        return None
    ctx.draft = local.draft
    return result

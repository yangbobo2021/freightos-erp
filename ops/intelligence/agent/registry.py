# SPDX-FileCopyrightText: 2026 yangbobo2021
"""The model chooses a capability, never a resource ID, an HTTP path or an actor."""

from dataclasses import dataclass

from ...foundation.roles import COMMERCIAL, DESK, LEADS, STAFF
from ...semantics.catalogue import allowed


@dataclass(frozen=True)
class Tool:
    title: str
    description: str
    roles: tuple = ()
    subject: str = ""

    def visible(self, role, subjects):
        return (not self.roles or role in self.roles) and (
            not self.subject or self.subject in subjects
        )


TOOLS = {
    "get_me": Tool("我的身份|My profile", "Signed-in user, workspace and role."),
    "get_business_calendar": Tool(
        "机构日历|Office calendar",
        "Current local date, time, weekday or calendar date calculation. No holiday assumptions.",
    ),
    "get_work_context": Tool(
        "当前工作|Current context", "Current view, selection and task progress."
    ),
    "explain_business": Tool(
        "业务说明|Business guidance",
        "Explain or compare forwarding concepts, stages, calculations and workflow rules. No record is required.",
    ),
    "get_enquiries": Tool(
        "客户询价|Customer enquiries",
        "Live customer RFQs, ownership, deadlines, clarification drafts, supplier bids, conversion and loss analysis. Read and prepare only.",
        DESK,
        "inbox",
    ),
    "get_my_tasks": Tool(
        "本人待办|My work",
        "My live open work, priorities, planning, absence or updates to the last plan.",
        subject="tasks",
    ),
    "get_upcoming_deadlines": Tool(
        "到期事项|Deadlines",
        "My upcoming deadlines by date or time.",
        subject="tasks",
    ),
    "get_exceptions": Tool(
        "异常核查|Exceptions",
        "Urgent work or active issues on one selected shipment.",
        subject="shipments",
    ),
    "get_team_workload": Tool(
        "团队工作量|Team workload", "Office workload by assignee and unassigned work.", LEADS
    ),
    "search_shipments": Tool(
        "检索单票|Shipment search",
        "Look up explicit shipment numbers or selected jobs.",
        subject="shipments",
    ),
    "get_shipment_details": Tool(
        "单票详情|Shipment details",
        "Status of one selected or explicitly identified shipment.",
        subject="shipments",
    ),
    "get_customer_profile": Tool(
        "客户档案|Customer profile",
        "Client file for one selected customer or job.",
        subject="customers",
    ),
    "analyze_profit": Tool(
        "单票毛利|Shipment profit",
        "Projected profit on one selected job, by currency.",
        COMMERCIAL,
        "charges",
    ),
    "prepare_action": Tool(
        "准备交接|Prepare handover",
        "Prepare a handover for review only. Never execute.",
        STAFF,
        "tasks",
    ),
}


def available(request):
    role = request.member.role
    subjects = allowed(role)
    return {name: tool.description for name, tool in TOOLS.items() if tool.visible(role, subjects)}


def title(name, en):
    return TOOLS[name].title.split("|")[en]

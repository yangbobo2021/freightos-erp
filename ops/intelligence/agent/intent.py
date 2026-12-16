# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Bind explicit time, ownership and filters before a model can ask for a read."""

import re
from dataclasses import dataclass

from .. import worklist
from . import calendar, knowledge, rfq_terms

PERSON = re.compile(
    r"我是谁|我叫什么|我的(?:账号|名字|身份|角色|岗位|职位|权限)|我(?:现在|当前)?(?:是|在)(?:什么|哪个|哪家|哪种)(?:公司|机构|岗位|角色|工作空间|部门)|"
    r"\b(?:who am i|my (?:name|identity|role|workspace|office|profile|permissions)|which (?:office|workspace) am i)\b"
)
CLOCK = re.compile(
    r"几月|几号|星期几|礼拜几|周几|几日|几点|当前时间|现在时间|现在是几|日期是|什么日子|今天是|今天的日期|今天日期|"
    r"(?:今天|明天|后天|现在|当前).{0,5}(?:日期|时间|年份)|哪一天|哪天|"
    r"\b(?:what(?:'s| is)? (?:the )?(?:current |local |office |today.s )?(?:date|time|day)|today.s date|day of (?:the )?week|what weekday)\b"
)
SCREEN = re.compile(
    r"当前(?:页面|视图|步骤|选中|工作进度)|我选中|做到哪|进行到哪|current (?:page|view|selection|step)|what (?:have i|did i) select"
)
TEAM = re.compile(
    r"团队|全组|小组|全公司|全机构|大家的|每个(?:人|同事)|\b(?:team|everyone|office workload|our workload)\b"
)
WORK = re.compile(
    r"待办|跟进|跟踪|优先级|任务|工作量|工作安排|工作计划|排[个下]?期|排一下|要处理|要做|要忙|有什么事|要盯|"
    r"到期事项|哪些事情|安排.{0,15}(?:事|工作)|截止时间|截止日期|"
    r"\b(?:to[ -]?dos?|agenda|assignments?|tasks?|workload|prioriti[sz]e|priorities|follow up|plan my|my work|deadlines?|on my plate|due)\b"
)
DUE = re.compile(r"截止|到期|期限|截点|\b(?:deadline|deadlines|due)\b")
CHRONO = re.compile(
    r"按(?:截止|到期|时限|时间|日期)|最早到期|chronological|earliest|by (?:due|deadline|time|date)"
)
PRIORITY = re.compile(
    r"优先级|紧急程度|优先处理|prioriti[sz]e|priorities|by priority|priority first"
)
ISSUE = re.compile(r"异常|风险|紧急事项|exceptions?|risks?|urgent items?")
HANDOVER = re.compile(r"交接|转交|移交|转派|hand[ -]?over|reassign|delegate")
PREPARE = re.compile(r"准备|拟[个一份]?|草稿|起草|帮我|prepare|draft")
OBJECT = re.compile(
    r"(?:这|该|本|所选|选中|当前|单)票|单票|(?:选中|这个|该)客户|\b(?:shipment|job|selected customer)\b"
)
CUSTOMER = re.compile(
    r"客户(?:情况|信息|资料|档案|画像|是谁|详情)|(?:customer|client) (?:profile|file|details)"
)
PROFIT = re.compile(r"毛利|利润|\bprofit\b")
DETAIL = re.compile(r"详情|情况|状态|进展|概况|怎么样|在哪|进度|details?|status|where is|progress")
REFERENCE = re.compile(r"(?<![a-z0-9])s\d{7,20}(?![a-z0-9])", re.I)
RECORD = re.compile(r"(?<![a-z0-9])[bqdtcm]\d{7,20}(?![a-z0-9])", re.I)
BLOCK = re.compile(
    r"发信|发送|付款|核销|审批|批准|过账|冲销|改为|标记|删除|新建|创建|新增|报价|发票|入账|账单|通知|货款|收款|开票|"
    r"\b(?:send|email|approve|pay|settle|post|submit|bill|invoice|create|delete|mark|complete|close|change|cancel shipment)\b"
)
REPORT = re.compile(
    r"报表|统计|按客户|平均|分组|准时率|票量|票数|任务数|完成率|收入|按承运人|report|group by|average|punctuality|rate of"
)
FOLLOW = re.compile(
    r"重新查|重排|重新安排|刷新|只看|仅看|其中|之前的|那.{0,10}呢|改成|不限类型|全部时限|refresh|replan|check again|only|instead|what about|all types|all dates"
)
FORBIDDEN = re.compile(
    r"其他人|别人的|其他公司|同事|客户|空运|海运|进口|出口|已完成|已处理|已办|排除|不含|不包括|不要|除了|"
    r"\b(?:someone|others?|customer|client|exclude|except|without|completed|finished|import|export|air|sea|ocean|not)\b"
)
OUTSIDE = re.compile(
    r"未来几天|接下来几天|工作日|节假日|周末|月底|月初|小时|几周|这几天|几点|\b(?:few days|weekend|hours?|what time)\b"
)
NARROW = re.compile(r"只(?:看|查|显示|列出|要)|仅(?:看|查|显示|列出)|筛选|\bonly\b")
URGENT = re.compile(r"(?:只看|仅看|只查|只要|只显示)?紧急(?!程度)(?:事项)?|\burgent(?: items?)?\b")
SELF = re.compile(r"我自己|我的|本人|分配给我|指派给我|我负责|\b(?:my|mine|assigned to me)\b")
PLANNERS = (
    "get_my_tasks",
    "get_upcoming_deadlines",
    "get_team_workload",
    "get_exceptions",
    "prepare_action",
)


@dataclass(frozen=True)
class Intent:
    tool: str
    personal: worklist.Request | None = None
    continuing: bool = False
    problem: str = ""
    personal_only: bool = False


def basic_requests(text):
    words = calendar.words(text)
    return [
        key
        for key, pattern in (
            ("get_me", PERSON),
            ("get_business_calendar", CLOCK),
            ("get_work_context", SCREEN),
        )
        if pattern.search(words)
    ]


def problem(text, *, team=False):
    """Do not drop an owner, a time condition or a qualifier on an edit."""
    value = TEAM.sub(" ", text) if team else text
    if FORBIDDEN.search(value) or worklist.OWNER.search(value):
        return "filter"
    if OUTSIDE.search(value) or calendar.UNSUPPORTED.search(value):
        return "date"
    if NARROW.search(value):
        for pattern in (
            calendar.DURATION,
            calendar.AFTER,
            calendar.POINT,
            calendar.PERIOD,
            CHRONO,
            PRIORITY,
            URGENT,
        ):
            value = pattern.sub(" ", value)
        _, unknown = worklist.tokens(value)
        if unknown.strip("?!。"):
            return "filter"
    return ""


def identify(ctx, question):
    text = calendar.words(question)
    prior = ctx.plan
    selected = ctx.screen["selected_kinds"]
    ctx.business = knowledge.interpret(ctx, question)
    if ctx.business:
        return Intent(knowledge.EXPLAIN if ctx.business.abstract else knowledge.ENQUIRIES)
    if rfq_terms.INTAKE.fullmatch(question):
        return Intent(knowledge.ENQUIRIES)
    if BLOCK.search(text) or REPORT.search(text):
        return
    if HANDOVER.search(text) and PREPARE.search(text):
        return Intent("prepare_action", continuing=bool(prior))
    if CUSTOMER.search(text) and re.search(r"(?<![a-z0-9])c\d{7,20}(?![a-z0-9])", text):
        return Intent("get_customer_profile")
    if (
        OBJECT.search(text)
        or REFERENCE.search(text)
        or (
            selected
            and (
                CUSTOMER.search(text)
                or PROFIT.search(text)
                or "shipments" in selected
                and ISSUE.search(text)
                and not re.search(r"我|本人|\bmy\b", text)
            )
        )
    ):
        if PROFIT.search(text):
            return Intent("analyze_profit")
        if CUSTOMER.search(text):
            return Intent("get_customer_profile")
        if ISSUE.search(text):
            return Intent("get_exceptions")
        if DETAIL.search(text):
            return Intent("get_shipment_details")
        if REFERENCE.search(text) and re.search(
            r"检索|搜索|查找|查一下|查询|search|find|look up", text
        ):
            return Intent("search_shipments")
        return
    if RECORD.search(text):
        return
    if SCREEN.search(text):
        return Intent("get_work_context")
    if PERSON.search(text) and not WORK.search(text):
        return Intent("get_me")
    if TEAM.search(text) and (WORK.search(text) or DUE.search(text)):
        return Intent(
            "get_team_workload",
            continuing=bool(prior.get("team") and FOLLOW.search(text)),
            problem=problem(text, team=True),
        )
    leave = bool(calendar.CLEAR.search(text) or calendar.AWAY.search(text))
    if CLOCK.search(text) and not (WORK.search(text) or leave):
        return Intent("get_business_calendar")
    if ISSUE.search(text) and re.search(r"我|本人|\bmy\b", text):
        return Intent("get_exceptions", personal_only=True, problem=problem(text))
    previous = prior or (
        ctx.thread.memory.get("scope", {}).get("agenda") if ctx.carry and ctx.thread else None
    )
    continuing = bool(
        previous
        and (
            leave
            or FOLLOW.search(text)
            or CHRONO.search(text)
            or PRIORITY.search(text)
            or not WORK.search(text)
            and (calendar.POINT.search(text) or calendar.PERIOD.search(text))
        )
    )
    personal = worklist.interpret(
        text, previous, tracking=bool(selected or ctx.req.data.get("shipment"))
    )
    continuing = continuing or bool(personal and personal.followup)
    if leave and not previous and not WORK.search(text):
        return Intent("get_my_tasks", problem="missing")
    if not (personal or continuing or WORK.search(text)):
        return
    if (
        getattr(personal, "choice", None)
        and not prior
        and not (CHRONO.search(text) or PRIORITY.search(text) or leave)
    ):
        return Intent("get_my_tasks", personal=personal, continuing=personal.followup)
    if (
        not continuing
        and not leave
        and not TEAM.search(text)
        and not re.search(
            r"我|我的|本人|今天|明天|未来|接下来|待办|优先级|^安排|\b(?:i|my|me|today|tomorrow|next|upcoming)\b",
            text,
        )
    ):
        return
    if worklist.OTHER.search(text) and not leave:
        return
    if issue := problem(text):
        return Intent("get_my_tasks", problem=issue)
    if (
        personal
        and personal.clarify == "filter"
        and not (continuing or CHRONO.search(text) or PRIORITY.search(text))
    ):
        return Intent("get_my_tasks", problem="filter")
    tool = "get_upcoming_deadlines" if DUE.search(text) and not continuing else "get_my_tasks"
    if continuing and prior.get("team") and not SELF.search(text):
        tool = "get_team_workload"
    return Intent(tool, personal=personal, continuing=continuing)

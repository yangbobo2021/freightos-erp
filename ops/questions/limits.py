# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Recognize only explicit workspace summaries. Never turn an unknown request into one."""

import re

from rest_framework.exceptions import ValidationError

from .intents import PATTERNS

OVERVIEW = re.compile(
    r"(?:请问|帮我|看看|查看|显示|打开|给我)?\s*(?:"
    r"(?:今天|今日|现在|当前)?(?:我|我们)?(?:最)?(?:要|需要|应该|该|有什么|有哪些|有)?"
    r"(?:先|优先|重点|紧急)?(?:处理|办|做|关注|跟进|安排|查看|待办|事项|异常|任务|待处理)"
    r"(?:什么|啥|哪些|哪几项|的)?(?:事情|业务|任务|事项|工作|待办|异常)?"
    r"|(?:今日|今天|当前|业务|工作)?(?:概览|概况|工作台|优先事项|待办清单|工作安排)"
    r"|(?:业务|工作)总览|"
    r"(?:show (?:me )?)?(?:workspace |office |daily |today.s |work )?(?:summary|overview|priorities|alerts|priority queue|dashboard|to.do list|agenda)(?: for today)?"
    r"|what (?:needs (?:my )?attention|(?:should|do) (?:I|we) (?:prioriti[sz]e|handle|do|work on)(?: first)?)(?: today)?"
    r")\s*[?。!.]?",
    re.I,
)
MARGIN = re.compile(
    r"(?:请问|查看|查)?(?:本月|这个月)?的?(?:预计|预估)?(?:业务)?(?:毛利|利润)(?:是多少|如何|有多少|多少)?[?。!]?"
    r"|(?:gross profit|profit|margin)(?: this month)?(?: by currency)?[?!.]?",
    re.I,
)
EXCLUSIONS = re.compile(
    r"排除|剔除|不要(?:算|包括|显示)?|不算|不含|不包括|不计|不是|除了|除外|以外|"
    r"非(?:空|海|水|陆|铁|公|内|外|进|出|快|普|冷|危|直|已|本|我|客户|标准)|"
    r"大于|小于|高于|低于|不超过|超过|不低于|不少于|至少|至多|多于|少于|[<>≥≤]|"
    r"\b(?:except|exclude[sd]?|excluding|without|instead of|rather than|not|other than|non-|under|over(?=\s+\d)|more than|less than|above|below|at least|at most)\b",
    re.I,
)
UNSUPPORTED = re.compile(
    r"工资|薪资|信用评分|天气|餐厅|预测|预判|预计增长|明天|后天|未来|比(?:上|去|本|今|昨|前|这)(?:个|年|月|周|季|天)"
    r"|\b(?:tomorrow|forecasts?|predict(?:ion)?|vs\.?|versus|compared (?:with|to)|weather|salar(?:y|ies)|payroll|credit score)\b",
    re.I,
)
REQUEST = re.compile(
    r"代我|替我|自动(?:核销|开单|确认|提交|发送|收款|付款|结清)|帮我(?:提交|开票|审核|核销|付款|结清|发送)|直接(?:付款|开票|提交|修改|核销)|"
    r"^(?:please\s+)?(?:send|approve|submit|pay|transfer|post|issue|settle|cancel|delete|apply payments?)\b",
    re.I,
)


def check(q, text):
    if REQUEST.search(text):
        raise ValidationError(
            q.t(
                "这里只能查询。请在对应业务页面核对记录并办理，未提交任何操作。",
                "This is a read-only question. Open the relevant record to act. Nothing was submitted.",
            )
        )
    # These complete measure names include a negation. Any other exclusion
    # (including one following a known name) still requires manual filtering.
    remainder = text
    for code in (
        "service.undelivered",
        "service.unquantified",
        "service.awaiting",
        "modeluse.pending",
    ):
        remainder = PATTERNS[code].sub(" ", remainder)
    if EXCLUSIONS.search(remainder):
        raise ValidationError(
            q.t(
                "此查询不能可靠处理排除或阈值，请打开报表逐项筛选。",
                "Open the report to check exclusions or thresholds.",
            )
        )
    if UNSUPPORTED.search(text):
        raise ValidationError(
            q.t(
                "未能核实这个范围。请给出单一期间和可查指标。",
                "That scope is unclear. Choose one supported measure and one date range.",
            )
        )


def clarify(q):
    t = q.t
    return q.result(
        t(
            "还不能确定要查哪项业务。可输入单票、账单或运输编号，也可指定一个报表指标和期间。这次没有办理业务。",
            "I could not identify a business question. Give a shipment, bill or freight reference, or one measure and a period. No action was taken.",
        ),
        t("请说明查询目标", "Clarify what to look up"),
        options=[
            t("今天优先处理什么？", "What needs attention today?"),
            t("本月票量按运输方式", "Shipment volume this month by mode"),
            t("本周逾期任务按负责人", "Overdue tasks this week by owner"),
        ],
    )

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Interpret personal work questions without accepting owners, dates or paths from a model."""

import re
from dataclasses import dataclass
from unicodedata import normalize

# Independent facets, in any order. Consume the whole request before using the
# offline interpretation so an unknown customer, date or exclusion cannot vanish.
WORDS = {
    "refresh": r"重新查(?:询)?|再查(?:一遍|一次)?|刷新|更新一下|refresh|check again|recheck",
    "reset": r"不限时限|全部时限|所有时限|all dates|any date",
    "late_first": r"已?(?:逾期|过期|超期)(?:的|事项|任务)?(?:优先|在前|排在前面)|(?:overdue|past due)(?: items| tasks)? first",
    "both": r"不限类型|全部类型|所有类型|all types|both types",
    "late": r"已?逾期|已?过期|已?超期|超时|过了截止时间|overdue|past due|late",
    "future": r"以后到期|将来到期|未来到期|尚未到期|upcoming|future",
    "none": r"未设时限|没有期限|没有截止日期|no deadline|undated",
    "by": r"截至|截止到|到今天为止|through|by",
    "today": r"今天|今日|今儿|当天|today(?:'s)?",
    "deadline": r"到期|截止|到点|到时|due|deadlines?",
    "now": r"当前|现在|目前|眼下|手头上?|right now|now|currently",
    "only": r"只(?:看|查|显示|列出|要)?|仅(?:看|查|显示|列出)?|限定|筛选|only|just|filter",
    "change": r"改(?:成|为|看)|换(?:成|为)|其中|那|再看|how about|what about|instead",
    "mine": r"分配给我|指派给我|派给我|分派给我|我自己|本人|我|assigned to me|my|mine|i|me",
    "formal": r"正式任务|分派任务|已分派任务|跟进任务|assigned tasks?|formal tasks?",
    "task": r"任务|tasks?|assignments?",
    "signal": r"业务提醒|提醒|reminders?|alerts?",
    "todo": r"待办(?:事项|清单|列表)?[里中上]?|待处理事项|工作清单|工作安排|工作计划|to[ -]?dos?(?: list)?|agenda|worklist|pending items?|on my plate",
    "follow": r"跟[进踪]|跟催|盯[住下]?|追踪|追[一下]?|经办|关注|优先|安排|follow[ -]?up|track(?:ing)?|attention|prioriti[sz]e|priorities|focus|keep an eye",
    "do": r"处理|办理|办|完成|应对|干|做|handle|do|deal with|take care of|work on|tackle",
    "work": r"事项|事情|事[儿项]?|工作|活儿?|work|things?|items?",
    "open": r"尚未完成|还没(?:有)?完成|没(?:有)?完成|未(?:完成|结|处理|办完|办结|解决)|待处理|在办|还没做完|open|outstanding|unfinished|pending|incomplete",
    "all": r"全部|所有|all|everything",
    "query": r"些?什么|哪[些几]|啥|几[项个条件]|多少[项个条件]?|吗|[?]|what(?:'s)?|which|anything|how many",
    "list": r"列(?:出|举|一下|下)|整理|清单|列表|明细|查[看询]?|看[看下]?|显示|展示|说说|告诉|show|list|give|tell|find|check|summary of",
    "glue": (
        r"请问|能不能|能否|可以|帮忙|麻烦|需要|应该|负责|分配|分派|还有|一下|想知道|想|是|必须|所有的|"
        r"的|该|有|给|要|需|得|应|先|最|重点|请|帮|为|都|还|待|在|去|一|下|了|吧|呢|啊|呀|项|件|和|及|与|包括|"
        r"please|can|could|you|would|should|to|for|on|of|with|and|or|are|there|is|the|a|an|any|have|has|that|need[s]?|must|first|left|still|assigned"
    ),
}
TOKEN = re.compile("|".join(f"(?P<{name}>{pattern})(?![a-z])" for name, pattern in WORDS.items()))
OTHER = re.compile(
    r"这票|本票|该票|单票|工单|订舱|异常|报表|统计|平均|分组|按.*(?:负责人|客户|运输方式)|任务数|任务量|任务率|"
    r"新建|创建|建立|准备任务|起草|修改|任务(?:标题|名称|备注)|改为已|打开|进入|如何|怎么|^什么是|指标|视图|"
    r"^(?:please )?open (?:the )?(?:tasks|view)\b|"
    r"\b(?:report|average|task count|task punctuality|group by|by owner|per owner|metric|shipment|booking|exceptions?|create|draft|prepare|change task|how (?:do|can) i|go to)\b",
    re.I,
)
TIMING = re.compile(
    r"昨天|明[天日]|后天|[上下这本](?:周|个?月|季度|星期)|[前去今]年|[0-9]|之[前后]|以内|上午|下午|今晚|"
    r"\b(?:from|until|week|yesterday|tomorrow|month|year|morning|tonight)\b"
)
OWNER = re.compile(
    r"同事|其他人|别人|我们|团队|部门|公司|(?:指派|分配|分派)给(?!我)|"
    r"\b(?:team|everyone|office|company|they|our|we|his|her|their)\b"
)
UNSUPPORTED = re.compile(
    r"客户|紧急|空运|海运|进口|出口|不要|排除|不含|不包括|除了|删除|新增|取消|转交|审批|已完成|"
    r"标记|发送|通知|关闭|已办|(?<!未)办结|推迟|"
    r"\b(?:urgent|except|exclude|without|not|completed|closed|complete|delete|approve|send|assign|reschedule|mark)\b"
)


@dataclass(frozen=True)
class Selection:
    window: str
    nature: str


@dataclass(frozen=True)
class Request:
    choice: Selection | None
    followup: bool = False
    clarify: str = ""


WINDOWS = {
    "": ("全部时限", "all dates"),
    "due": ("逾期及今天到期", "overdue and due today"),
    "late": ("已逾期", "overdue only"),
    "today": ("今天到期", "due today only"),
    "future": ("以后到期", "upcoming"),
    "none": ("未设时限", "no deadline"),
}
TYPES = {
    "": ("待办", "tasks and reminders"),
    "task": ("跟进任务", "tasks only"),
    "signal": ("业务提醒", "reminders only"),
}
READS = {
    f"mine_{window or 'any'}_{nature or 'all'}": Selection(window, nature)
    for window in WINDOWS
    for nature in TYPES
}


def options(en):
    return {
        key: ("My " if en else "我负责的")
        + TYPES[read.nature][en]
        + " · "
        + WINDOWS[read.window][en]
        for key, read in READS.items()
    }


def may_select(text):
    words = normalize("NFKC", text).lower()
    return not any(pattern.search(words) for pattern in (OTHER, TIMING, OWNER, UNSUPPORTED))


def compatible(text, selection):
    """Check explicit facets even for paraphrases the local vocabulary cannot resolve."""
    tags, _ = tokens(normalize("NFKC", text).lower())
    if "late" in tags and selection.window != (
        "due" if "today" in tags and "deadline" in tags else "late"
    ):
        return False
    if tags & {"by", "late_first"} and selection.window != "due":
        return False
    if "today" in tags and not tags & {"late", "by"}:
        if selection.window not in ("due", "today"):
            return False
        if "deadline" in tags and selection.window != "today":
            return False
    if tags & {"future", "none"} and selection.window not in (tags & {"future", "none"}):
        return False
    if (
        ("formal" in tags or "task" in tags and "follow" not in tags)
        and "signal" not in tags
        and selection.nature != "task"
    ):
        return False
    return not ("signal" in tags and not tags & {"formal", "task"} and selection.nature != "signal")


def tokens(words):
    tags = set()
    rest = []
    pos = 0
    while pos < len(words):
        if words[pos] in " \t\n,。.!、~":
            pos += 1
        elif hit := TOKEN.match(words, pos):
            tags.add(hit.lastgroup)
            pos = hit.end()
        else:
            unknown = re.match("[a-z']+", words[pos:])
            end = pos + len(unknown[0]) if unknown else pos + 1
            rest.append(words[pos:end])
            pos = end
    return tags, "".join(rest)


def interpret(text, previous=None, *, tracking=False):
    """None leaves navigation, job enquiries and analytics to their own routers."""
    words = normalize("NFKC", text).strip().lower().replace("’", "'")
    if not words or len(words) > 300 or OTHER.search(words):
        return
    tags, rest = tokens(words)
    if tracking and not previous and "mine" not in tags:
        # "Which tasks?" continues the shipment enquiry unless the user asks
        # for their own list or for today's priorities.
        if "today" not in tags or not tags & {"follow", "do"}:
            return
    subjects = tags & {"task", "formal", "todo", "signal"}
    periods = tags & {"today", "late", "future", "none", "reset"}
    edit = bool(tags & {"only", "change", "reset", "both", "refresh", "late_first"})
    followup = bool(previous and (edit or (periods and not subjects and "mine" not in tags)))
    personal = "mine" in tags or "today" in tags
    if previous and not subjects and TIMING.fullmatch(rest):
        return Request(None, followup=True, clarify="time")
    if previous and edit and not subjects and UNSUPPORTED.search(words):
        return Request(None, followup=True, clarify="filter")
    if not (
        subjects
        and (personal or edit or tags & {"list", "query", "todo"})
        or personal
        and tags & {"do", "follow", "work", "open"}
        or followup
        and (subjects or periods or tags & {"both", "refresh", "late_first"})
        or "query" in tags
        and ({"today", "deadline"} <= tags or {"late", "work"} <= tags)
    ):
        return
    if not subjects and rest:
        # Questions about other business objects still belong to their own routers.
        return
    if (
        TIMING.search(words)
        or len(periods - {"today"}) > 1
        or ("today" in tags and tags & {"future", "none", "reset"})
    ):
        return Request(None, followup, "time")
    if OWNER.search(words):
        return Request(None, followup, "owner")
    if UNSUPPORTED.search(words):
        return Request(None, followup, "filter")
    if rest:
        # A free paraphrase can use the opt-in classifier. Never guess offline.
        return Request(None, followup, "filter" if followup or "mine" not in tags else "")
    old = previous if followup else {}
    window = old.get("window", "")
    if "reset" in tags:
        window = ""
    elif "late" in tags:
        window = "due" if "today" in tags and "deadline" in tags else "late"
    elif other := periods & {"future", "none"}:
        window = next(iter(other))
    elif "today" in tags or "by" in tags:
        window = "today" if ("deadline" in tags or "only" in tags) and "by" not in tags else "due"
    elif "deadline" in tags:
        return Request(None, followup, "time")
    elif not followup and not subjects and tags & {"do", "follow"} and "all" not in tags:
        window = "due"
    if "late_first" in tags and window != "due":
        return Request(None, followup, "filter")
    nature = old.get("nature", "")
    if "both" in tags or "signal" in tags and tags & {"task", "formal"}:
        nature = ""
    elif "signal" in tags:
        nature = "signal"
    elif "formal" in tags or "task" in tags and not tags & {"follow", "todo"}:
        nature = "task"
    elif subjects:
        nature = ""
    return Request(Selection(window, nature), followup)

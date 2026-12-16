# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Separate the evidence a question needs from how an optional model phrases it."""

import re
from dataclasses import dataclass
from functools import lru_cache

from rest_framework.exceptions import PermissionDenied

from ...foundation.roles import Role
from ...semantics.procedures import PHASES, definitions
from . import calendar, rfq_terms

CLAIMS = re.compile(
    r"(?:合计|共有?|目前|现有|已查到|查询到|当前|总计).{0,16}[\d一二三四五六七八九十百]+(?:\s*)(?:份|条|笔|票|个|%|单)|"
    r"\b\d+\s*(?:enquiries|inquiries|rfqs?)\b|(?:[eqstcb]\d{7,})|已(?:经)?(?:认领|报价|出具|发信|转单|分配|通知)",
    re.I,
)
EXPLAIN = "explain_business"
ENQUIRIES = "get_enquiries"

DEFINITION = re.compile(
    r"意思|含义|意味着|指什么|指的是|啥意|啥叫|是啥|是什么|什么是|怎么理解|什么叫|如何理解|怎么区分|"
    r"区别|差别|差异在哪|不同|一回事|一样吗|定义|解释|说说|我想了解|讲讲|介绍|科普|不懂|不明白|看不懂|用途|用来做什么|是做什么|干嘛|干什么|咋办|用在哪|哪一步|哪个环节|是不是要|是否需要|"
    r"怎么(?:样)?(?:才|能|算|做|进|转|用|操|处|走|办|到|核|审|切|变|从|看|报)|如何|怎样|流程|口径|怎么算|怎么计算|计算方法|计算公式|"
    r"什么(?:情况|条件|时候|要求|含义|步骤)|哪些条件|先做哪|为什么.{0,6}(?:不能|没法|无法|不可以)|谁能|谁可以|需要什么|"
    r"\b(?:explain|define|definition|describe|mean(?:ing|s)?|difference|differ|distinguish|versus|vs|"
    r"how (?:can|do|to|is|are|does|should)|what (?:is|are|does|do)|why (?:can't|cannot|can not)|"
    r"calculated?|requirements?|walk me through|tell me about)\b"
)
RECORD = re.compile(
    r"(?<![a-z0-9])[a-z]\d{7,20}(?![a-z0-9])|(?:这|该|本|所选|选中|当前)(?:一?票|单票|客户|任务)|"
    r"\b(?:this|my|the selected|that) (?:shipment|job|customer|task)\b"
)
# A request about a specific record needs that record, even when it contains a stage name.
TARGET = re.compile(
    r"(?:这|该|那|本|当前|已?选中|所选)(?:条|份|票|笔|个|一份|条客户|份客户)?(?:询价|询盘|询单)|"
    r"(?:这份|这条|选中|所选|当前这笔|这一份)(?:为什么|为何|怎么|处于|是|还|卡在|显示)|"
    r"\b(?:this|that|selected|current) (?:customer )?(?:rfq|[ei]nquiry)\b"
)
WHY = re.compile(r"为什么|怎么还|为何|为啥|什么原因|哪里没|卡在|为什么会|怎么会|\bwhy\b")
REQUEST = re.compile(
    r"多少|几(?:条|个|份|票|笔|单)|哪些(?!(?:条件|资料|字段|步骤|内容|材料|东西|事项|项目|要点))|有没|有没有|列出|查(?:找|看|询|一下)|筛选|"
    r"帮我(?:查|看|安排|处理|跟进)|待跟进的|今日|今天|昨天|本月|上月|本周|最近|近期|今年|这周|"
    r"\b(?:which|how many|how much|count|list|show me|find|today|yesterday|this month|recently|now|currently)\b"
)
# A named phase with a learning question is a concept unless a clause
# actually asks for data or work. Product labels alone never establish a lookup.
QUESTION_FORM = re.compile(
    r"什么|啥|谁|哪一?种|哪些|怎样|怎么|为何|有何|还是|明白|清楚|懂|[吗嘛么呀啊]$|"
    r"\b(?:who|what|how|why|when|where|can you)\b"
)
OVERVIEW = re.compile(
    r"(?:状态|阶段|环节)(?:都有|总共|一共|有|分别是|包括|分为|分成|分)?(?:哪些|几种|几个|几步|多少|什么)|"
    r"(?:哪些|几种|几个|几步|多少)(?:询价|客户询价|不同的|业务)?(?:状态|阶段|环节)|"
    r"\b(?:stages|statuses)\b"
)
OPERATING = re.compile(
    r"认领|接手|改派|分配|指派|负责人|分派|当前|目前|现在|几时|条件下|名单|客户名|编号|截止|"
    r"\b(?:claim|assign|owner|assigned|due|customer name)\b"
)
STAGE_FOLLOW = re.compile(
    r"^(?:那|还有|那么|再说说|另外|那再看看).{1,36}(?:呢|呐|吗|[?？])(?:[?？])?$|"
    r"^(?:and|what about|how about) .{1,70}$"
)
SAME = re.compile(
    r"这(?:[两二三四五六2-6](?:种|个)(?:阶段|状态|环节|步骤)?|样的?|一?类|一?种|个状态|个阶段|些)|它们|刚才的|上述|其中|那(?:类|种)|"
    r"\b(?:of (?:these|those|them)|like (?:this|that)|such|in (?:this|that) (?:stage|status))\b"
)
BY_STAGE = re.compile(
    r"(?:各(?:个|种)?|每(?:个|种)|按|这些|所有)(?:询价)?(?:阶段|状态|环节)(?:分组)?|"
    r"\b(?:at|in|for|by|across) (?:each |all )?(?:stages?|status(?:es)?)\b"
)
EACH = re.compile(r"分别|各自?|每种|每个阶段|每个状态|\b(?:each|respectively)\b")
COUNTS = re.compile(r"多少|几(?:条|个|份|票|笔|单)|数量|\b(?:how many|counts?)\b")
# Split between requests, never on a comma between the terms being compared.
BREAK = re.compile(
    r"[?？！!。;\n]+|[,，](?=(?:那|请|帮我|还有|再|目前|现在|今天|我|要|共|哪些|多少|有几|how many|which|what about))|"
    r"(?<=意思)(?=(?:那|目前|现在|有|今天))|\s+(?=and (?:how many|which|what about))"
)
TODAY_PRIORITY = re.compile(
    r"(?:今天|今日).{0,14}(?:优先|先处理|跟进|要处理)|(?:优先|先处理|跟进).{0,10}(?:今天|今日)|"
    r"\b(?:prioriti[sz]e|tackle|follow up|handle|focus on) .{0,30}today\b|\btoday.{0,32}priorit"
)
PERSON = re.compile(r"我(?!们)|本人|\b(?:i|my|mine|me)\b")
PREPARE = re.compile(
    r"安排(?:一下|下|优先级)?|处理这|帮我处理|该怎么做|怎么处理|下一步|如何处理|"
    r"\b(?:organise|organize|prioriti[sz]e|take care of|handle|next step)\b"
)
# Broad subjects supply context for the narrower phrase, e.g. 'quotation approval'.
GENERAL = {"rfq.process", "rfq.stages", "quotes.offer", "shipments.job", "tasks.work"}
MAX_TERMS = 6


@dataclass(frozen=True)
class Reading:
    """Only local scope words and public definition IDs, never model-proposed parameters."""

    query: str
    topics: tuple = ()
    choices: tuple = ()
    stage: str = ""
    breakdown: tuple = ()
    current: bool = False
    priority: bool = False
    planning: bool = False
    analysis: bool = False
    abstract: bool = False
    unclear: bool = False

    @property
    def facets(self):
        facets = []
        if self.topics or self.abstract:
            facets.append("explain")
        if not self.abstract:
            facets.append("read")
        if self.analysis or self.priority:
            facets.append("analyse")
        if self.planning:
            facets.append("prepare")
        return facets


def literal(word):
    token = re.escape(word.lower()).replace(r"\ ", r"\s+")
    if word.isascii():
        return r"(?<![a-z])" + token + r"(?![a-z])"
    return token


@lru_cache(maxsize=1)
def index():
    # The index is static business metadata. Resolve visibility again before using any entry.
    result = {}
    for rule in definitions(Role.ADMIN).values():
        for alias in rule.names:
            result.setdefault(alias.lower(), []).append(rule.key)
    expression = "|".join(literal(name) for name in sorted(result, key=len, reverse=True))
    return result, re.compile(expression)


def matches(text, *, screen=""):
    aliases, pattern = index()
    found = []
    for match in pattern.finditer(text):
        ids = aliases[re.sub(r"\s+", " ", match[0])]
        if len(ids) > 1:
            scoped = [key for key in ids if key.startswith(screen + ".")]
            if len(scoped) == 1:
                ids = scoped
        for key in ids:
            if key not in found:
                found.append(key)
    if "ocean.request" in found and re.search(
        r"空运\s*(?:和|与|、|跟|及)\s*海运订舱|air (?:and|vs) (?:sea|ocean) booking", text
    ):
        found.insert(found.index("ocean.request"), "air.request")
    if "air.request" in found and re.search(
        r"海运\s*(?:和|与|、|跟|及)\s*空运订舱|(?:sea|ocean) (?:and|vs) air booking", text
    ):
        found.insert(found.index("air.request"), "ocean.request")
    if re.search(r"审批|审核|复核|approve|approval", text):
        if "bills.review" in found:
            found = [x for x in found if x != "rfq.approval"]
        elif "quotes.offer" in found and not rfq_terms.SUBJECT.search(text):
            found = [
                "quotes.review" if x == "quotes.offer" else x for x in found if x != "rfq.approval"
            ]
    if "quotes.offer" in found and re.search(r"转单|转成单票|convert", text):
        found = ["quotes.convert" if x == "quotes.offer" else x for x in found]
    if re.search(
        r"单票\s*(?:和|与|、|跟)|(?:和|与|、|跟)\s*单票|shipment and|and (?:a )?shipment\b", text
    ):
        return tuple(dict.fromkeys(found))
    specific = [key for key in found if key not in GENERAL]
    return tuple(dict.fromkeys(specific or found))


def rfq_stages(keys):
    return tuple(key[4:] for key in keys if key.startswith("rfq.") and key[4:] in PHASES)


def known_context(ctx):
    previous = ctx.history.get("terms", ()) if ctx.carry else ()
    visible = definitions(ctx.req.member.role)
    return tuple(k for k in previous if k in visible)


def stage_index(text, keys, *, enquiry_context):
    """Only an explicit request for the workflow vocabulary can request the index."""
    if not enquiry_context or any(k not in ("rfq.process", "rfq.stages") for k in keys):
        return False
    if RECORD.search(text) or TARGET.search(text) or rfq_terms.CLAIM.search(text):
        return False
    if operational_query(text):
        return False
    if not OVERVIEW.search(text):
        return False
    # A list of labels can be answered from the directory. Requests to count
    # records in those stages must retain their live scope.
    remainder = OVERVIEW.sub(" ", text)
    return not REQUEST.search(re.sub(r"\b(?:list|show me|how many)\b", " ", remainder))


def operational_query(rest):
    if any(
        p.search(rest)
        for p in (
            OPERATING,
            rfq_terms.PERSONAL,
            rfq_terms.ANALYSIS,
            rfq_terms.BLOCK,
            rfq_terms.DUE,
            rfq_terms.RECENT,
            rfq_terms.MATCH,
        )
    ):
        return True
    return any(re.search(p, rest) for p in rfq_terms.LENSES.values())


def explain_clause(text, keys, prior):
    if REQUEST.search(text) or RECORD.search(text) or TARGET.search(text):
        return False
    if rfq_terms.CLAIM.search(text):
        return False
    if len(keys) == 1 and (keys[0] == "rfq.stages" or rfq_stages(keys)):
        _, labels = index()
        if labels.fullmatch(text.strip(' "“”「」')):
            return True
    if DEFINITION.search(text):
        if rfq_terms.ANALYSIS.search(text) and WHY.search(text):
            return False
        if re.search(r"\bwhat is (?:the |our )?(?:enquiry |rfq )?(?:win|conversion) rate\b", text):
            return False
        return True
    if rfq_stages(keys) and QUESTION_FORM.search(text):
        return not operational_query(rfq_terms.PHRASES.sub(" ", text))
    if prior and STAGE_FOLLOW.search(text) and keys:
        return True
    return False


def candidate_topics(keys, role):
    if not keys:
        return ()
    visible = definitions(role)
    if any(k not in visible for k in keys):
        raise PermissionDenied()
    return keys


def interpret(ctx, question):
    """Local evidence requirements. The external service may classify and refine them."""
    if rfq_terms.INTAKE.fullmatch(question):
        return
    text = calendar.words(question)
    prior = known_context(ctx)
    page = ctx.view.get("route", "").startswith("/rfqs")
    screen = ctx.view.get("kind", "")
    parts = [s.strip(" ,，") for s in BREAK.split(text) if s.strip(" ,，")]
    keys = []
    remaining = []
    asking = False
    for part in parts:
        terms = matches(part, screen=screen)
        if stage_index(part, terms, enquiry_context=page or rfq_terms.SUBJECT.search(part)):
            asking = True
            keys.append("rfq.stages")
        elif explain_clause(part, terms, prior):
            asking = True
            keys.extend(terms)
        else:
            remaining.append(part)
    topics = tuple(dict.fromkeys(keys))
    if "rfq.stages" in topics and rfq_stages(topics):
        topics = tuple(k for k in topics if k != "rfq.stages")
    query = " ".join(remaining)
    if not query and asking:
        if not topics and prior and SAME.search(text):
            topics = prior
        if not topics and not (page and re.search(r"阶段|状态|流程|\b(?:stage|status)\b", text)):
            return
        choices = candidate_topics(topics, ctx.req.member.role)
        # A broad subject is not evidence for an unfamiliar label. A model may
        # resolve a paraphrase to an authorised concept, but cannot invent one.
        vague = topics == ("rfq.process",) and re.search(
            r"状态|阶段|中[“「\"]|里的?待|拿价|卡在哪|流程里|\b(?:status|stage)\b", text
        )
        if vague or not topics:
            topics = ()
            choices = tuple(k for k in definitions(ctx.req.member.role) if k.startswith("rfq."))
            if not choices:
                raise PermissionDenied()
        return Reading("", topics, choices, abstract=True, unclear=len(topics) > MAX_TERMS)
    if not query:
        return
    linked = tuple(k for k in (topics or prior) if k.startswith("rfq."))
    by_stage = BY_STAGE.search(query)
    separate = bool((EACH.search(query) or by_stage) and COUNTS.search(query))
    refers = bool(linked and (SAME.search(query) or STAGE_FOLLOW.search(query) or separate))
    stages = rfq_terms.stage_words(query)
    target = bool(TARGET.search(query) or rfq_terms.REFERENCE.search(query))
    is_enquiry = (
        rfq_terms.requested(ctx, text)
        or (refers or topics and linked or stages or page and by_stage)
        and (REQUEST.search(query) or separate)
        or (page or linked)
        and target
    )
    if not is_enquiry:
        return
    inherited = rfq_stages(linked) if not stages and (refers or topics) and not target else ()
    categories = stages or inherited
    if separate and not categories and (by_stage or "rfq.stages" in linked):
        categories = tuple(PHASES)
    grouped = categories if separate and len(categories) > 1 else ()
    # A count followed by a separate request for today's personal priorities
    # has two scopes. Preserve the first scope, then intersect it on the server.
    priorities = [part for part in remaining if TODAY_PRIORITY.search(part) and PERSON.search(part)]
    priority = bool(priorities and len(remaining) > 1 and REQUEST.search(query) and not target)
    if priority:
        query = " ".join(s for s in remaining if s not in priorities)
    analysis = bool(rfq_terms.ANALYSIS.search(query) or rfq_terms.REPEAT.search(query))
    preparing = bool(PREPARE.search(text) or rfq_terms.CLAIM.search(query))
    choices = candidate_topics(topics, ctx.req.member.role)
    return Reading(
        query,
        topics,
        choices,
        stage=next(iter(inherited), "") if not grouped else "",
        breakdown=grouped,
        current=target,
        priority=priority,
        planning=preparing,
        analysis=analysis,
        unclear=(
            (len(categories) > 1 and (not grouped or analysis or preparing or priority or target))
            or len(topics) > MAX_TERMS
            or priority
            and (len(priorities) != 1 or not simple_priority(priorities[0]))
        ),
    )


def simple_priority(text):
    # Extra conditions in a second clause must never be dropped.
    rest = SAME.sub("", re.sub(r"今天|今日|\btoday\b", "", text))
    rest = re.sub(
        r"其中|我|哪些|哪几份|本人|应该|需要|要|帮忙|帮|先|优先|处理|跟进|一下|办|件|的|必须|请|还|有|最|安排|询价|客户|优|"
        r"\b(?:and|which|what|do|i|should|need|to|my|me|first|ones|prioriti[sz]e|handle|tackle|focus on|follow up|enquiries|rfqs?)\b",
        "",
        rest,
    )
    return not re.search(r"[\w%<>]", rest)


def may_suggest(text):
    """A learning question may map a paraphrase to a public rule, not to a file."""
    words = calendar.words(text)
    return not any(
        test.search(words) for test in (REQUEST, RECORD, TARGET, rfq_terms.CLAIM, rfq_terms.BLOCK)
    )


def model_topics(ctx):
    """Role-visible vocabulary only, never the contents of a previous turn or a file."""
    if ctx.discover_terms:
        return {key: rule.title for key, rule in definitions(ctx.req.member.role).items()}
    reading = ctx.business
    if not reading or reading.unclear or not reading.choices:
        return {}
    allowed = definitions(ctx.req.member.role)
    return {key: allowed[key].title for key in reading.choices if key in allowed}


def resolve(ctx, ids):
    catalogue = definitions(ctx.req.member.role)
    if any(key not in catalogue for key in ids):
        raise PermissionDenied()
    return [catalogue[key] for key in ids]


def explain(ctx, q, ids, reply=None):
    if reply is None:
        reply = q.result("", q.t("业务说明", "Business guidance"))
    entries = resolve(ctx, ids) if len(ids) <= MAX_TERMS else []
    if not entries:
        reply["answer"] = q.t(
            "还不能确定你指的术语。请给出页面上的名称或分开询问。没有查询业务记录。",
            "I could not identify the terms. Use the labels on the page or ask separately. No records were read.",
        )
        return reply
    rows, lines = [], []
    if ctx.business and ctx.business.abstract and not ctx.business.topics:
        # A paraphrase is an interpretation. Present the real labels so the
        # operator can check what matched without mistaking it for a live state.
        reply["proof"]["matching_note"] = q.t(
            "模型根据你的描述匹配了以下术语。请核对名称，尚未查询具体记录。",
            "The model matched your wording to these terms. Check the labels. No records were read.",
        )
        lines.append(reply["proof"]["matching_note"])
    for entry in entries:
        data = entry.public(q.req.member.role)
        row = {k: v[q.en] if isinstance(v, list) else v for k, v in data.items()}
        if data["restricted"]:
            row["step"] = q.t(
                "当前岗位只能查看这项说明，请交由有权限的同事办理。",
                "Your role can review the guidance. Ask an authorised colleague to take this step.",
            )
        lines.append(row["title"] + "\n" + row["meaning"])
        if row["step"]:
            lines.append(
                row["step"] if row["restricted"] else q.t("下一步，", "Next step · ") + row["step"]
            )
        rows.append(row)
    proof = reply["proof"]
    proof["definitions"] = rows
    # Plain text remains useful to API clients, copying, saved history and screen readers.
    if reply["answer"]:
        proof["live_answer"] = reply["answer"]
        lines.append(reply["answer"])
    reply["answer"] = "\n".join(lines)
    return reply

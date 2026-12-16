# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Resolve explicit desk conditions locally, including ranges and cross-page refinements."""

import re
from datetime import date
from functools import lru_cache

from ...airports import airport_code
from ...movement import Direction, Mode
from ...regions import master_data
from ...rfq.analytics import REGIONS
from ...semantics.rfq import STAGES
from . import calendar

REFERENCE = re.compile(r"(?<![a-z0-9])e\d{7,20}(?![a-z0-9])")
SUBJECT = re.compile(r"询价|询盘|询单|回价|\b(?:rfqs?|[ei]nquir(?:y|ies)|supplier bids?)\b")
# A delimited customer message is data. Its contents cannot select actions or a model.
INTAKE = re.compile(
    r"^(?:(?:请|麻烦)?(?:帮我|替我|我要|给我|请)?(?:登记|新增|新建|创建|录入|收录|记录|起草|建)"
    r"(?:一|这)?(?:个|条|票|份|笔|封)?(?:新的?)?(?:客户)?(?:询价|询盘|询单)(?:单|草稿)?"
    r"|(?:please )?(?:draft|register|record|create|log|add) (?:(?:a|an|this) )?"
    r"(?:new )?(?:customer )?(?:rfq|[ei]nquiry)(?: draft)?)"
    r"[ \t]*(?:[:：]|\r?\n)[ \t]*(?P<source>.*)$",
    re.I | re.S,
)
CLAIM = re.compile(
    r"^(?:(?:请|麻烦)?(?:帮我|我要|我来|给我|替我|请)?(?:先)?(?:认领|接手)|(?:请)?(?:把|将).{0,28}(?:分派|分配|指派)给我|(?:please )?(?:claim |assign .+ to me))"
)
BIDS = re.compile(r"供应商|比价|比选|回价|采购价|supplier|bids?")
CLARIFY = re.compile(
    r"缺什么|缺哪些|还缺|缺少|缺项|缺失|补资料|补充|补齐|补件|追问|澄清|追一封|询问|missing|clarif|ask for|follow.up draft"
)
SINGLE = re.compile(
    r"^(?:帮我|请)?(?:查看|打开|分析|查一下)?(?:该|本|这|当前|选中|这条|这份|这票|这个|这笔|当前这条)(?:客户)?(?:询价|询盘)|下一步|进展|怎么处理|跟进建议|详情|状态如何|详情如何|next (?:step|action)|this (?:rfq|enquir)|details|selected (?:rfq|enquir)"
)
# Never translate a negation, hypothetical or multi-step instruction to an assignment.
BLOCK = re.compile(
    r"不要|不用|取消|批准|审批通过|撤销|冲销|发送|发出|发给|发信|推送|删除|创建|新建|登记|标记|通知|支付|核销|转给|移交给|确认成交|自动转单|并且?|如果|假如|\b(?:don't|not|never|cancel|send|submit|approve|post|delete|create|if)\b"
)
ANALYSIS = re.compile(
    r"复盘|转化率?|成交率|流失原因|损失|输单|丢单|响应时间|平均|准时率|达标率|成单率|未成交原因|分析|统计|win rate|lost business|convert|conversion|average|on.time|analysis|report"
)
COMPARE = re.compile(
    r"为什么|下降|变化|降低|提高|比较|对比|相较|环比|相比|上升|\b(?:why|compare|drop|change|fall|fell|growth|decline)\b"
)
REPEAT = re.compile(
    r"(?:经常|频繁|多次|很多|反复|高频).{0,16}(?:很少|没有|低|少|不|未).{0,5}(?:转单|成单|成交|转化)|(?:repeat|frequent).{0,36}(?:low|rarely|few)"
)
SLOW = re.compile(
    r"(?:回复|回[复应]|响应|答复|报价)(?:太|过|不够|比较|速度)?(?:慢|迟|不及时)|slow (?:reply|response|quote)"
)
REFINE = re.compile(
    r"只看|只查|改成|改为|其中|重查|刷新|仅看|仅查|那.{0,12}呢|看看|^按|^(?:空运|海运|出口|进口|未报价|快超时|无人认领)|\b(?:only|refresh|instead|what about|just|of those)\b"
)
FOLLOW_UP = re.compile(
    r"(?:(?:我|本人)?(?:需要?|应该?|要|得|待)(?:由)?我?(?:来)?(?:跟踪(?:处理)?|跟进|处理)|(?:我|本人)(?:今天)?(?:来)?(?:跟踪(?:处理)?|跟进|处理)|\bfollow[ -]?up\b)"
)
DUE = re.compile(r"截止|到期|到时限|\bdue\b|deadline")
FRESH = re.compile(r"收[到件]|新[的收进增来]|接[到收]|received|new")
PERSONAL = re.compile(
    r"我的|我负责|我在跟|要我(?:今天|今日)?(?:来)?(?:优先)?(?:跟进|跟踪|处理)|我今天|我需要|我应|我跟踪|我跟进|我有哪些|本人|我手上|分给我|\b(?:my|mine|should i|do i need to)\b"
)
MATCH = re.compile(r"(?:客户|customer)\s*[\u201c\"「']([^\u201d\"」']{1,120})[\u201d\"」']")
C_NUMBER = re.compile(r"(?<![a-z0-9])c\d{7,20}(?![a-z0-9])")
RECENT = re.compile(
    rf"(?:最近|过去|近|过往|last |past )\s*({calendar.NUMBER})\s*(?:个)?(自然日|天|日|周|月|days?|weeks?|months?)"
)
LENSES = {
    "unowned": r"无人(?:认领|负责|跟进|接手|处理)|未(?:认领|分配|分派|指派)|待认领|没[有]?(?:人|负责人)(?:认领|跟进|接手|负责|处理)?|unassigned|unclaimed|no owner",
    "no_reply": r"(?:未|尚未|没|还没)(?:有)?(?:首响|响应|答复|回复|回客户|回[过信])|unanswered|no (?:reply|response)|awaiting first response",
    "no_quote": r"(?:未|尚未|还没|没)(?:有)?(?:出具|给出|发出|给客户)?(?:报价|报过价)|unquoted|not yet quoted|no quote",
    "soon": r"(?:快[要]?|即将|马上[要]?|临近|快到|接近)(?:超时|逾期|截止|到期|到时限|时限)|临期|预警|将超时|due soon|at risk",
    "reply_late": r"(?:首响|首次响应|首次回复)(?:已|已经)?(?:超时|逾期)|late first response",
    "quote_late": r"(?:报价|出具)(?:已|已经)?(?:超时|逾期)|late (?:quote|quotation)",
    "late": r"超时|逾期|延误|过期未处理|overdue|past due",
    "issued": r"已(?:经)?(?:出具|发出)?报价|已出具|already quoted",
    "open": r"在办|正在处理|进行中|未结案|未关闭|待处理|待跟进|open|active",
    "closed": r"已结案|已关闭|closed",
}
STEP = {
    "feedback": r"待(?:客户)?(?:反馈|确认|答复)|等(?:待)?客户(?:反馈|回复|答复)|未收到客户回复|awaiting (?:customer )?(?:feedback|decision)",
    "waiting": r"待(?:客户)?补(?:件|充|资料)|等客户补件|awaiting details",
    "buying": r"等待?(?:供应商)?回价|待(?:供应商)?回价|awaiting supplier",
    "accepted": r"已接受(?:但还没|未|待)?(?:转单)?|接受待转单|待转单|ready to convert",
    "lost": r"(?:已经?|已确认)?流失(?!原因)|lost (?:enquiries|rfqs?)",
    "won": r"已(?:经)?(?:转单|成单|成交)(?!率)|won (?:rfqs?|enquiries)",
    "review": r"待核对|待审核资料|unreviewed",
    "revise": r"待改报|需要重新报价|reprice",
    "declined": r"客户拒绝|客户拒报|refusals?",
    "expired": r"报价过期|expired offers?",
    "approval": r"待审批|待批复|pending approval",
    "release": r"待出具|ready to issue",
    "price": r"待报价|待核价|prepare quote",
    "source": r"待询运价|待采购|source rates",
    "supplement": r"补件待核对|review changes",
}
for _key, _title in STAGES.items():
    _zh, _en = _title.split("|")
    STEP[_key] = "|".join(
        filter(None, (re.escape(_zh), r"\b" + re.escape(_en.lower()) + r"\b", STEP.get(_key)))
    )

# The longest desk labels take precedence over embedded stages. Start each
# match at the earliest alias so that the prefix of 等待客户反馈 is retained.
PHRASES = re.compile(
    "|".join(
        f"(?P<{k}>{STEP[k]})" for k in sorted(STEP, key=lambda k: -len(STAGES[k].split("|")[0]))
    )
)


def stage_words(text):
    return tuple(dict.fromkeys(m.lastgroup for m in PHRASES.finditer(MATCH.sub(" ", text))))


GROUP = {
    "customer": r"按客户|哪些客户|客户分组|by customer|which (?:clients?|customers?)",
    "lane": r"按航线|按线路|by (?:lane|route)",
    "owner": r"按(?:负责人|销售|业务员)|by owner",
    "mode": r"按运输方式|by mode",
    "week": r"按周|每周|by week",
    "loss": r"按原因|流失原因|by reason",
    "channel": r"按渠道|by channel",
}
CHANNEL = {
    "portal": r"客户门户|门户|portal",
    "mail": r"邮件|邮件导入|email",
    "desk": r"手工|人工录入|manual",
    "studio": r"智能方案|studio",
}


def requested(ctx, text):
    if SUBJECT.search(text) or REFERENCE.search(text):
        return True
    if ANALYSIS.search(text) and (REPEAT.search(text) or SLOW.search(text) or "报价" in text):
        return True
    if REPEAT.search(text) and "客户" in text:
        return True
    on_page = ctx.view.get("route", "").startswith("/rfqs")
    previous = (
        (ctx.thread.memory.get("scope") or {}).get("rfq") if ctx.thread and ctx.carry else None
    )
    if (on_page or previous) and (
        REFINE.search(text)
        or ANALYSIS.search(text)
        or any(re.search(p, text) for p in LENSES.values())
    ):
        return True
    return bool(
        (on_page or previous and previous.get("id"))
        and (CLAIM.search(text) or CLARIFY.search(text) or SINGLE.search(text) or BIDS.search(text))
    )


def one(options, text):
    matched = [key for key, pattern in options.items() if re.search(pattern, text)]
    if len(matched) > 1:
        raise calendar.Unclear()
    return matched[0] if matched else None


@lru_cache(maxsize=1)
def locations():
    places = {
        k: i
        for i, c in master_data()["countries"].items()
        for k in (i.lower(), c["zh"], c["en"].lower())
    }
    places.update(
        {
            "上海": "shanghai",
            "shanghai": "shanghai",
            "上海浦东": "CNPVG",
            "法兰克福": "DEFRA",
            "洛杉矶": "USLAX",
            "伦敦": "GBLHR",
            "纽约": "USJFK",
            "香港": "HK",
            "美国": "US",
            "英国": "GB",
            "uk": "GB",
            "usa": "US",
            "中国大陆": "CN",
        }
    )
    regions = dict(zip(("亚洲", "欧洲", "大洋洲", "非洲", "美洲"), REGIONS, strict=True))
    places.update(regions)
    places.update({r: r for r in REGIONS})
    return places


@lru_cache(maxsize=1)
def route():
    names = "|".join(re.escape(k) for k in sorted(locations(), key=len, reverse=True))
    token = rf"(?:{names}|[a-z]{{5}}|[a-z]{{3}})(?![a-z])"
    return re.compile(rf"(?<![a-z])({token})\s*(?:发往|到|至|→|[-–>]+|to)\s*({token})")


def location(term):
    place = locations().get(term)
    if place:
        return place
    place = airport_code(term.upper())
    if len(place) != 5 or place[:2].lower() not in locations():
        raise calendar.Unclear()
    return place


def dates(text, today):
    past = RECENT.search(text)
    if past:
        rest = RECENT.sub("", text, count=1)
        if RECENT.search(rest) or calendar.resolve(rest, today).start:
            raise calendar.Unclear()
        count = calendar.number(past[1])
        days = count * (
            7
            if past[2].startswith(("周", "week"))
            else 30
            if past[2].startswith(("月", "month"))
            else 1
        )
        if not 1 <= days <= 366:
            raise calendar.Unclear()
        return calendar.Dates(today - (days - 1) * calendar.DAY, today)
    year = re.search(r"今年|去年|this year|last year", text)
    if year:
        if calendar.resolve(text[: year.start()] + text[year.end() :], today).start:
            raise calendar.Unclear()
        y = today.year - int(year[0] in ("去年", "last year"))
        return calendar.Dates(date(y, 1, 1), today if y == today.year else date(y, 12, 31))
    return calendar.resolve(text, today)


def bind_customer(req, text):
    from ...models import Customer

    codes = C_NUMBER.findall(text)
    words = MATCH.findall(text)
    if len(codes) + len(words) > 1:
        raise calendar.Unclear()
    if not (codes or words):
        return ""
    query = {"number__iexact": codes[0]} if codes else {"name__iexact": words[0]}
    ids = list(
        Customer.objects.filter(workspace=req.workspace, **query).values_list("pk", flat=True)[:2]
    )
    if len(ids) != 1:
        raise calendar.Unclear()
    return str(ids[0])


def bind(ctx, text, previous):
    if re.search(
        r"排除|不含|不要|除了|以外|或者|除去|未成交(?!原因)|个别|仅部分|不限条件|指定负责人|其他人|别人的|上个月初|(?:低于|大于|超过|高于|小于|至少|不足)|[<>%]|(?:exclude|except|without|less than|over \d|under \d|\bor\b)",
        text,
    ):
        raise calendar.Unclear()
    carry = bool(previous and REFINE.search(text))
    f = dict(previous or {}) if carry else {}
    if (
        not carry
        and ctx.carry
        and ctx.view.get("route") in ("/rfqs", "/rfqs/")
        and not re.search(r"所有|全部|不限|重置|全公司|\ball\b", text)
    ):
        f = dict(ctx.view.get("filters", {}))
    for k in ("page", "group_page"):
        f.pop(k, None)
    if "不限时间" in text or "all dates" in text:
        for k in ("from_on", "through", "due_from", "due_through"):
            f.pop(k, None)
    analyze = bool(ANALYSIS.search(text) or REPEAT.search(text) or SLOW.search(text))
    group = one(GROUP, text)
    if group or analyze:
        f["by"] = group or ("customer" if REPEAT.search(text) else "loss")
        f.pop("segment", None)
        f.pop("pattern", None)
        if REPEAT.search(text):
            f["pattern"] = "repeat"
    if SLOW.search(text):
        f["loss"] = "response"
        f["stage"] = "lost"
    elif not REPEAT.search(text):
        stages = stage_words(text)
        if len(stages) > 1:
            raise calendar.Unclear()
        if stages:
            f["stage"] = stages[0]
    if not group and re.search(r"按[\u4e00-\u9fa5]{1,9}(?:分组|统计|分析)|\bby [a-z]+", text):
        raise calendar.Unclear()
    channel = one(CHANNEL, text)
    if channel:
        f["channel"] = channel
    if PERSONAL.search(text):
        f["owner"] = str(ctx.req.member.pk)
    if ref := bind_customer(ctx.req, text):
        f["customer"] = ref
    clean = C_NUMBER.sub("", MATCH.sub("", text))
    lanes = route().findall(clean)
    if len(lanes) > 1:
        raise calendar.Unclear()
    if lanes:
        origin, dest = map(location, lanes[0])
        if origin in REGIONS or dest == "shanghai":
            raise calendar.Unclear()
        f["origin"] = origin
        for k in ("destination", "destination_region"):
            f.pop(k, None)
        f["destination_region" if dest in REGIONS else "destination"] = dest
        clean = route().sub("", clean)
    for key, types in (("mode", Mode), ("direction", Direction)):
        options = {
            str(v): re.escape(str(v.label)) + r"|\b" + re.escape(v.value.replace("_", " ")) + r"\b"
            for v in types
        }
        options.update(
            {"ocean": r"海运|\b(?:ocean|sea)\b", "road": r"公路|陆运|\broad\b"}
            if key == "mode"
            else {"cross_trade": r"第三国|三角贸易|\bcross[ -]trade\b"}
        )
        if value := one(options, clean):
            f[key] = value
        for pattern in options.values():
            clean = re.sub(pattern, " ", clean)
    if re.search(
        r"最近(?!的?\s*(?:\d|[一二两三四五六七八九十]))|近期|前段时间|你负责|别人|其他公司|同事|工作日",
        clean,
    ):
        raise calendar.Unclear()
    current = dates(clean.replace("每周", "按周"), ctx.today)
    workload = (
        FOLLOW_UP.search(clean) or "优先处理" in clean or "prioritize" in clean
    ) and not DUE.search(clean)
    due = bool((workload or DUE.search(clean)) and not FRESH.search(clean))
    if due and workload and current.start == current.end == ctx.today:
        # Work due by today includes the backlog. "Due today" means today only.
        f["due_through"] = str(current.end)
    elif current.start:
        a, b = ("due_from", "due_through") if due else ("from_on", "through")
        f.update({a: str(current.start), b: str(current.end)})
    scopes = []
    for key, pattern in LENSES.items():
        if re.search(pattern, clean):
            scopes.append(key)
            clean = re.sub(pattern, " ", clean)
    if (
        "今天" in text
        and scopes
        and set(scopes) <= {"soon", "late"}
        and not (due or FRESH.search(text))
    ):
        f.pop("from_on", None)
        f.pop("through", None)
    if scopes:
        old = f.get("scope")
        prior = [old, *f.get("also", "").split(",")] if old and carry and "其中" in text else []
        scopes = list(dict.fromkeys(s for s in [*scopes, *prior] if s and s != "all"))
        f["scope"] = scopes[0]
        f.pop("also", None)
        if len(scopes) > 1:
            f["also"] = ",".join(scopes[1:])
    elif due and not current.start:
        f["scope"] = "due"
    if "最新" in text or "newest" in text:
        f["order"] = "recent"
    check_words(clean)
    if any(not isinstance(v, (str, int)) for v in f.values()):
        raise calendar.Unclear()
    return {k: str(v) for k, v in f.items() if v != ""}


def check_words(clean):
    # Strip recognized constraints first. Unexpected names, numeric limits or
    # unsupported conditions never turn a narrow query into an office-wide one.
    clean = PHRASES.sub(" ", clean)
    for p in (*GROUP.values(), *CHANNEL.values()):
        clean = re.sub(p, " ", clean)
    for p in (
        REPEAT,
        RECENT,
        calendar.DURATION,
        calendar.POINT,
        calendar.PERIOD,
        SUBJECT,
        ANALYSIS,
        COMPARE,
        REFINE,
        FOLLOW_UP,
        PERSONAL,
        FRESH,
        DUE,
        SLOW,
    ):
        clean = p.sub(" ", clean)
    clean = re.sub(
        r"上月|按周|今年|去年|这周|最近|目前|最新|现在|哪些|哪个|全部|所有|所有人|无人|需要|什么|还没|没有|尚未|帮忙|帮我|请问|能否|能不能|查一下|看一下|一下|多少|几条|几个|几份|几票|几笔|如何|显示|查询|列出|查找|筛选|情况|处于|客户|报价|处理|跟进|原因|建议|优先|比较|应当|应该|当前|团队|公司|机构|工作台|结果|范围|全量|不限时间|重置|全公司|我们|因为|业务|首响|首报|潜在|经常|频繁|很少|低频|高频|速度|成交|转化|丢了|成单|发生|是否|哪个|怎么|本期|统计|数量|总共|仍然|已经|仍未|为何|進口|为啥|和|以及|且|还|就|多|有|都|最|没|哪|要|谁|我|请|你|的|一|了|吗|查|找|看|呢|是|在|把|给|到|从|按|中|新|收|个|啊|呀|里|来|及|间|至|共|条|票|笔|份|让|与|下|哪|该|量|去|那|这|为|需",
        "",
        clean,
    )
    clean = re.sub(
        r"\b(?:please|show|list|what|which|are|give|me|the|all|my|have|been|there|where|can|you|i|we|our|should|do|how|many|find|and|requests?|for|from|to|of|on|with|customers?|clients?|freight|this|last|year|dates|did|is|did|business|quotes?|quotes|newest|first|only|received|today|as|now|any|about|us|in|a|by|lose|lost|because|were|due|help|follow up|current|team)\b",
        "",
        clean,
    )
    if re.search(r"[\w%]", clean):
        raise calendar.Unclear()

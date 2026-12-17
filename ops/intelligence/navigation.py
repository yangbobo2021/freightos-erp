# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Map unambiguous phrases to data. Any remainder prevents applying the whole plan."""

import re
from datetime import timedelta

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..interaction.changes import unsupported
from ..movement import Category, Direction, Mode
from ..semantics.catalogue import SUBJECTS
from ..semantics.fields import label
from ..semantics.indicators import EXTRA
from . import targets
from .settlement import movement
from .targets import OPEN

PAGES = {
    "首页": "home",
    "工作台": "home",
    "home": "home",
    "运营分析": "reports",
    "运营报表": "reports",
    "reports": "reports",
    "作业台": "studio",
    "studio": "studio",
    "决策": "decisions",
    "decisions": "decisions",
    "集装箱": "containers",
    "委托箱": "inbox",
    "委托收件箱": "inbox",
    "票据": "bills",
    "票": "shipments",
    "业务": "shipments",
    "收付款": "remittances",
    "jobs": "shipments",
    "air bookings": "air-bookings",
    "ocean bookings": "ocean-bookings",
}
for key, spec in SUBJECTS.items():
    for title in [key, *spec.title.split("|")]:
        PAGES[title.casefold()] = key

ALIASES = {
    "编号": "number",
    "票号": "number",
    "单票号": "number",
    "客户名": "customer_name",
    "重量": "weight",
    "方式": "mode",
    "方向": "direction",
    "起运港": "origin",
    "目的港": "destination",
    "贸易术语": "incoterm",
    "金额": "amount",
    "备注": "notes",
    "客户参考号": "reference",
    "参考号": "reference",
    "件数": "packages",
    "reference": "reference",
    "job number": "number",
    "weight": "weight",
    "amount": "amount",
    "gross weight": "weight",
}
VIEW = r"(?:统计|汇总|切换为|用.+图|plot |summarize |sum |选择|选中|高亮|只看|筛选|增加列|显示列|只显示|隐藏列|移除列|显示字段|列出字段|添加列|清除(?:所有|全部)?筛选|清空筛选|取消分组|取消排序|展开(?:关联|原始)?(?:凭据|证据|单证|原件)|按.+(?:排序|降序|升序|分组)|切到|select\s|highlight\s|filter\s|sort by\s|group by\s|show columns\s|add columns?\s|hide columns?\s|clear filters|show evidence|expand evidence)"
TICKET = r"(?:(?:为|给)?(?:本票|这票|这张单票|当前单票|所选单票)?(?:创建|新建|建立|准备|安排|起草)(?:一个|一条)?(今天|明天|后天)?(?:到期的?)?(紧急)?(?:跟进)?任务|(?:create|draft|prepare)\s+(?:an?\s+)?(urgent\s+)?(?:follow-up )?task(?: due (today|tomorrow))?)[\s:：,，]+(.+)"
EDIT = r"(?:(?:将|把)?(?:本票|这票|单票|所选单票)?(客户参考号|参考号|贸易条款|订舱号|分单号|备注)(?:修改为|改为|改成|更新为|填为|设为)|(?:change|set|update) (?:the )?(reference|incoterm|booking|notes) to )\s*(.+)"


def names(kind, words):
    spec = SUBJECTS.get(kind)
    if not spec:
        raise unsupported()
    keys = {name.casefold(): k for k in spec.fields for name in [k, *label(spec, k).split("|")]}
    keys.update(
        {
            name.casefold(): item.name
            for item in EXTRA.get(kind, ())
            for name in [item.name, *item.title.split("|")]
        }
    )
    for word, key in ALIASES.items():
        keys.setdefault(word, key)
    if kind in ("charges", "remittances", "bills"):
        keys.update({"往来单位": "party", "收付方向": "direction", "party": "party"})
    if kind == "shipments":
        keys.update(
            {
                "客户": "customer_name",
                "customer": "customer_name",
                "状态": "stage",
                "客户账期": "customer.terms_days",
                "毛利率": "margin_pct",
                "毛利": "actual_profit",
                "目的港超支率": "destination_overrun_pct",
                "margin": "margin_pct",
                "gross profit": "actual_profit",
                "credit term": "customer.terms_days",
            }
        )
    else:
        keys["状态"] = "state"
    result = []
    for value in re.split(r"\s*(?:、|，|,|和|与|\band\b)\s*", words.strip(), flags=re.I):
        key = keys.get(value.strip().casefold())
        if not key:
            raise unsupported()
        result.append(key)
    return result


def modifiers(words):
    phrase = words.casefold().strip()
    filters = {}
    for field, enum in (("mode", Mode), ("direction", Direction), ("category", Category)):
        for key, title in enum.choices:
            for name in (str(title), key):
                if phrase.startswith(name):
                    filters[field] = key
                    phrase = phrase[len(name) :].lstrip()
                    break
            if field in filters:
                break
    return filters, phrase.removeprefix("的").strip()


def focus(view):
    selected = view.get("selected", [])
    if len(selected) != 1 or selected[0]["kind"] != "shipments":
        raise ValidationError("请先选中一张单票，再准备变更。")
    return selected[0]


def fill(text, view, request):
    if hit := re.fullmatch(TICKET, text, re.I | re.S):
        ref = focus(view)
        day = hit[1] or hit[4] or ""
        offset = {"明天": 1, "tomorrow": 1, "后天": 2}.get(day.casefold(), 0)
        return dict(
            op="fill",
            action="tasks.create",
            arguments=dict(
                shipment=ref["id"],
                title=hit[5].strip(),
                priority="high" if hit[2] or hit[3] else "normal",
                owner=request.member.pk,
                due_on=str(timezone.localdate() + timedelta(days=offset)),
            ),
        )
    if hit := re.fullmatch(EDIT, text, re.I | re.S):
        ref = focus(view)
        key = names("shipments", hit[1] or hit[2])[0]
        return dict(
            op="fill",
            action="shipments.partial_update",
            target=ref["id"],
            version=ref.get("version"),
            arguments={key: hit[3].strip()},
        )
    if hit := re.fullmatch(
        r"(?:(?:把)?(?:草稿|任务)(标题|名称|备注)(?:改为|改成|修改为)|change (?:draft|task) (title|notes) to )\s*(.+)",
        text,
        re.I | re.S,
    ):
        key = "notes" if (hit[1] or hit[2]).casefold() in ("备注", "notes") else "title"
        return dict(op="fill", append=True, arguments={key: hit[3].strip()})


def part(text, kind):
    if hit := re.fullmatch(
        r"(?:(?:切换为|用|切到|显示|plot )\s*(柱状图|条形图|折线图|环形图|bar chart|line chart|donut chart)(?:展示|显示)?)",
        text,
        re.I,
    ):
        return [
            dict(
                op="chart",
                value={
                    "折线图": "line",
                    "line chart": "line",
                    "环形图": "donut",
                    "donut chart": "donut",
                }.get(hit[1].casefold(), "bar"),
            )
        ]
    if hit := re.fullmatch(r"(汇总|统计|sum |summarize )\s*(平均|average )?\s*(.+)", text, re.I):
        metric = "avg" if hit[2] else "sum"
        dims = (
            []
            if hit[3] in ("票数", "单票数", "记录数", "count")
            else [metric + ":" + k for k in names(kind, hit[3])]
        )
        return [dict(op="metrics", value=["count", *dims])]
    if hit := re.fullmatch(OPEN + r"(.+?)(?:列表|页面|视图| list| view)?", text, re.I):
        target = hit[1].strip().casefold()
        if target in ("表格", "卡片", "图表", "table", "cards", "chart"):
            value = {"表格": "table", "卡片": "cards", "图表": "chart"}.get(target, target)
            return [dict(op="layout", value=value)]
        if target in PAGES:
            return [dict(op="open", kind=PAGES[target])]
        fields, rest = modifiers(target)
        key = PAGES.get(rest or "单票")
        if key and fields:
            return [dict(op="open", kind=key), dict(op="filter", value=fields)]
    if hit := re.fullmatch(r"(?:只看|筛选(?:出|为)?|filter (?:by )?)\s*(.+)", text, re.I):
        fields, rest = modifiers(hit[1])
        if rest in ("", "业务", "单票", "shipments") and fields:
            return [dict(op="filter", value=fields)]
        if m := re.fullmatch(r"([\w ]+?)(?:为|是|等于|=| is )\s*([^，,、且和]+)", hit[1], re.I):
            key = names(kind, m[1])[0]
            return [dict(op="filter", value={key: m[2].strip()})]
    if re.fullmatch(r"清(?:除|空)(?:所有|全部)?筛选(?:条件)?|clear filters", text, re.I):
        return [dict(op="reset")]
    if hit := re.fullmatch(
        r"(?:按(.+?)(?:进行)?(降序|升序|分组)(?:排列|排序)?|sort by (.+?) (asc(?:ending)?|desc(?:ending)?)|group by (.+))",
        text,
        re.I,
    ):
        words = names(kind, hit[1] or hit[3] or hit[5])
        if hit[2] == "分组" or hit[5]:
            return [dict(op="group", value=words)]
        sign = "-" if hit[2] == "降序" or (hit[4] or "").casefold().startswith("desc") else ""
        return [dict(op="sort", value=[sign + k for k in words])]
    if text in ("取消分组", "取消排序"):
        return [dict(op="sort" if text == "取消排序" else "group", value=[])]
    if hit := re.fullmatch(
        r"(显示列|只显示|显示字段|列出字段|添加列|增加列|隐藏列|移除列|show columns|add columns?|hide columns?)\s*[:：]?\s*(.+)",
        text,
        re.I,
    ):
        op = (
            "add"
            if re.match(r"添加|增加|add", hit[1], re.I)
            else "remove"
            if re.match(r"隐藏|移除|hide", hit[1], re.I)
            else "columns"
        )
        return [dict(op=op, value=names(kind, hit[2]))]
    if re.fullmatch(r"高亮(?:所有)?异常(?:数据|单票|记录|业务)?|highlight exceptions", text, re.I):
        return [dict(op="mark", value="exceptions")]
    if hit := re.fullmatch(
        r"(选中|选择|高亮|select|highlight)\s*(?:第\s*(\d+)\s*(?:条|行|票)|(?:row|#)\s*(\d+)|(?:单票|账单|报价)?\s*([A-Za-z][\w-]{2,39}))",
        text,
        re.I,
    ):
        op = "select" if hit[1].casefold() in ("选中", "选择", "select") else "highlight"
        if hit[4]:
            return [dict(op=op, number=hit[4])]
        return [dict(op=op, position=int(hit[2] or hit[3]))]
    if re.fullmatch(
        r"展开(?:关联|原始)?(?:凭据|证据|单证|原件)(?:和原始凭据)?|(?:show|expand) evidence",
        text,
        re.I,
    ):
        return [dict(op="evidence")]
    raise unsupported()


def plan(request, text, view, *, continuing=False):
    if not isinstance(text, str):
        return
    words = (
        re.sub(r"^(?:请(?:帮我)?|帮我|please\s+)", "", text.strip(), flags=re.I)
        .strip()
        .rstrip("。.!！")
    )
    if hit := re.fullmatch(
        r"(?:回查|查阅|追溯|查看|打开|核对|展开)(?:本票|这票|这张单票|当前单票|所选单票)的?(?:全部|所有)?(?:业务|关联|原始)?(凭据|证据|原件|凭据清单|证据链)"
        r"|(?:show|trace|review|open) (?:all )?(?:this |the )?(?:shipment|job)(?:'s)? (evidence|originals|sources)",
        words,
        re.I,
    ):
        return [dict(op="trail", files=(hit[1] or hit[2]).casefold() in ("原件", "originals"))]
    if phrase := targets.target(words):
        index = targets.Index(request)
        candidates = index.literal(phrase)
        if len(candidates) == 1:
            return [dict(op="open", view=next(iter(candidates)))]
        if candidates:
            raise ValidationError("找到多个视图，请同时说明所属业务或报表。")
    if op := movement(request, words, view) or fill(words, view, request):
        return [op]
    if continuing and re.match(
        r"(?:只看|筛选|按.+分组|清空筛选|清除筛选|filter by|group by|clear filters)", words, re.I
    ):
        # A follow-up to an authorised report changes its totals, not the table behind it.
        return
    if not re.match(OPEN + "|" + VIEW, words, re.I):
        return
    kind = view.get("kind")
    result = []
    for phrase in re.split(
        r"\s*(?:，|,|；|;|然后|再(?=按)|\bthen\b)\s*(?=" + VIEW + "|" + OPEN + ")",
        words,
        flags=re.I,
    ):
        ops = part(phrase, kind)
        result.extend(ops)
        for op in ops:
            if op["op"] == "open":
                kind = op["kind"]
    return result

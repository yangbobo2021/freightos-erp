# SPDX-FileCopyrightText: 2026 yangbobo2021
"""The report vocabulary is an allow-list. No expression gets executed as a query."""

import re

from ..movement import Category, Direction, Mode
from .finance import ACTIVITY, period_key

# Keep more specific measures above the natural-language defaults.
METRICS = {
    **ACTIVITY,
    "advice.adoption": r"建议采纳率|采纳率|adoption rate",
    "advice.overridden": r"人工改选|推翻建议|overrides?",
    "advice.useful": r"建议有效率|usefulness",
    "advice.plans": r"建议数|方案数|decision count|plan count",
    "advice.payouts": r"智能付款申请|payment proposals?",
    "quotes.conversion": r"报价转化率?|报价成交率?|成交转化|转化率|(?:quote )?conversion",
    "quotes.accepted": r"成交报价|成交单数|accepted quotes?|quotes? won",
    "quotes.offers": r"报价量|报价数|多少(?:个|份)?报价|quotes? (?:volume|count)|how many quotes",
    "tasks.overdue": r"逾期(?:的)?(?:任务|待办)|overdue (?:tasks|work)",
    "tasks.pending": r"未完成(?:的)?(?:任务|待办)|open tasks|pending tasks",
    "tasks.ontime": r"任务按时|task punctuality",
    "tasks.unassigned": r"未分配任务|unassigned tasks",
    "air.confirmed": r"(?:空运|航空)订舱确认率|air (?:booking )?confirmation rate",
    "air.orders": r"(?:空运|航空)订舱(?:数|量)?|air bookings?",
    "flights.arr_ontime": r"航班(?:到达)?准点率?|flight arrival punctuality",
    "flights.flights": r"航班数|多少(?:个)?航班|flight count|how many flights",
    "ocean.acceptance": r"海运订舱(?:成功|接受)率|ocean booking acceptance",
    "ocean.requests": r"海运订舱(?:申请量?|数|量)?|ocean bookings?",
    "porttime.terminal": r"码头滞留|terminal dwell",
    "carriage.ontime": r"承运交接准时率|handover punctuality",
    "carriage.issues": r"承运异常|carrier incidents",
    "service.current_eta_hit": r"(?:最新|当前)(?:到达)?准点率|current arrival punctuality",
    "service.etd_hit": r"出发准点率|离港准点率|departure punctuality",
    "service.eta_hit": r"准点率|准时率|on.time (?:arrival|rate)|punctuality",
    "service.arr_delay": r"到达延误|平均晚到|arrival delay",
    "service.dwell": r"滞留天数|dwell time",
    "volume.missing_kg": r"缺(?:少)?毛重|missing weight",
    "volume.kg": r"毛重|总重|gross weight",
    "volume.cbm": r"总体积|体积汇总|cubic met(?:res|ers)|\bcbm\b",
    "volume.pieces": r"件数|总件数|pieces|package count",
    "volume.teu": r"标准箱|\bteus?\b",
    "volume.actual": r"实际箱量|actual container count",
    "volume.delivered": r"签收票量|已签收票数|deliveries",
    "volume.jobs": r"票量|票数|单票数?|业务量|货量|多少(?:张|个|笔)?(?:票|单|业务)|几票|shipment volume|job count|how many (?:jobs|shipments)|\bshipments?\b",
    "profit.estimated_cost": r"待开净成本|unbilled net costs?",
    "profit.estimated_revenue": r"待开净收入|unbilled net revenue",
    "profit.billed_cost": r"已开净成本|billed net costs?",
    "profit.billed_revenue": r"已开净收入|billed net revenue",
    "profit.profit_delta": r"毛利较报价|报价毛利差额|profit vs quote",
    "profit.quoted_buy": r"报价买价|quoted buy",
    "profit.quoted_sell": r"报价售价|quoted sales",
    "profit.quoted_profit": r"报价(?:业务)?毛利|quoted (?:gross )?profit",
    "profit.margin_pct": r"利润率|业务毛利率|gross (?:profit )?margin|margin rate|毛利率|margin (?:%|percentage|ratio)|profit margin",
    "profit.estimated_profit": r"(?:未|待)开(?:账|票)?毛利|\bunbilled profit",
    "profit.billed_profit": r"已开账毛利|实开毛利|\bbilled profit",
    "profit.negative": r"亏损(?:了)?(?:多少|几)票|多少(?:单|票)(?:业务)?亏损|loss.making shipments?|亏损票数|亏损单量|loss.making jobs",
    "profit.profit": r"毛利|利润|gross profit|\bprofit\b|\bmargin\b",
    "profit.revenue": r"净收入|营收|net revenue",
    "profit.cost": r"净成本|net cost",
    "costs.variance": r"开账差额|billing variance",
    "costs.accrued": r"已预提金额|accrued costs?",
    "costs.pass_amount": r"代收代付金额|pass.through amount",
    "costs.estimated_AR": r"待开(?:票|账)?应收|应收预估|unbilled ar|预估应收|estimated (?:revenue|ar|receivables?)",
    "costs.estimated_AP": r"待开(?:票|账)?应付|应付预估|unbilled ap|预估应付|estimated (?:cost|ap|payables?)",
    "costs.billed_AR": r"已开(?:账|票|立)应收|billed (?:ar|receivables?)",
    "costs.billed_AP": r"已开(?:账|票|立)应付|billed (?:ap|payables?)",
    "costs.settled_AR": r"已核销应收|settled (?:ar|receivables?)",
    "costs.settled_AP": r"已核销应付|settled (?:ap|payables?)",
    "payable_age.overdue": r"过期应付|逾期(?:的)?未付款|past.due payables?|逾期应付|应付逾期|overdue (?:ap|payables?)",
    "aging.overdue": r"欠款逾期|客户(?:的)?逾期欠款|逾期(?:的)?未收款|过期应收|past.due receivables?|逾期应收|应收逾期|overdue (?:ar|receivables?)",
    "payable_age.balance": r"应付账龄|待付账款|供应商欠款|(?:我们)?还欠供应商|\bwe (?:still )?owe\b|outstanding (?:ap|payables?)|应付|payable aging|\bap\b|\bpayables?\b",
    "aging.balance": r"(?:客户)?(?:还)?欠(?:了)?我们|客户欠款|未结应收|(?:应收)?未收余额|应收账龄|(?:应收)?未收款|(?:clients?|customers?) (?:still )?owe (?:us|our office)|outstanding (?:ar|receivables?)|应收|未收账款|receivable aging|\bar\b|\breceivables?\b",
}
GROUPS = {
    "customer": r"客户|customers?|clients?",
    "event": r"凭证类型|凭证类别|voucher events?|event types?",
    "side": r"收付方向|account side",
    "currency": r"费用原币|source currency",
    "party": r"往来单位|往来方|收付方|供应商|part(?:y|ies)|suppliers?|counterpart(?:y|ies)",
    "carrier": r"承运人|航司|船公司|carriers?|airlines?",
    "mode": r"运输方式|方式|modes?",
    "direction": r"进出口|流向|业务方向|方向|directions?",
    "lane": r"航线|线路|routes?|(?:trade )?lanes?",
    "category": r"货类|货型|货物类型|cargo type|category",
    "equipment": r"装载单元|箱型|equipment",
    "owner": r"责任人|负责人|经办人|owners?",
    "team": r"经办团队|团队|(?:handling )?teams?",
    "origin": r"起运地|始发港|origins?(?! countr)",
    "destination": r"目的地(?!国)|目的港|destinations?(?! countr)",
    "from_country": r"起运国|origin countr(?:y|ies)",
    "to_country": r"目的国|目的地国家|destination countr(?:y|ies)",
    "band": r"账龄分档|账龄|age bands?|aging buckets?",
    "kind": r"类别|方案类型|建议类型|(?:plan )?type",
    "stage": r"业务状态|阶段|节点|stages?|status",
    "job": r"单票|shipments?",
    "item": r"费用项目|费目|charge items?",
    "state": r"状态|state",
    "incoterm": r"贸易术语|incoterms?",
    "feedback": r"经办反馈|staff feedback",
    "strategy": r"比选策略|objective",
    "engine": r"建议引擎|decision engine",
    "assessment": r"最新复盘|latest assessment",
    "reviewer": r"审核人|reviewer",
    "service": r"服务类型|service",
    "priority": r"优先级|priority",
    "flight": r"航班号|flight code",
    "leg": r"航段类型|leg type",
    "consol": r"集运|consolidation",
    "aircraft": r"机型|aircraft",
    "office": r"公司或分支|分支|office",
}
BY = {
    "effective": r"按(?:凭证)?生效日|按凭证日期|by (?:effective|voucher) date",
    "issued": r"按开账日|by (?:invoice|issue) date",
    "created": r"按(?:开单|创建|建单|费用登记|费用创建)日|by charge (?:entry|creation) date|by creat(?:ion|ed) date",
    "etd": r"按(?:预计离港|计划离港|ETD)|by ETD",
    "eta": r"按(?:预计到达|计划到达|ETA)|by ETA",
    "depart": r"按实际(?:离港|出发)|by actual departure",
    "arrive": r"按实际(?:到港|到达)|by actual arrival",
    "deliver": r"按签收日|by delivery date",
    "due": r"按(?:账单)?到期日|by due date",
}
MODES = {k.value: re.escape(k.label) + "|\\b" + k.value + "\\b" for k in Mode}
MODES["ocean"] += r"|\bsea\b"
MODES["parcel"] += r"|包裹|快件"
MODES["air"] += r"|航空"
DIRECTIONS = {k.value: re.escape(k.label) + r"|\b" + k.value + r"s?\b" for k in Direction}
DIRECTIONS["cross_trade"] += r"|\bcross.trade\b"
DIRECTIONS["domestic"] += r"|国内"
CARGO = {k.value: re.escape(k.label) + r"|\b" + k.value + r"\b" for k in Category}
CARGO["cold"] += r"|冷链|冷藏|reefer"
CARGO["fresh"] += r"|易腐|perishables?"
CARGO["medical"] += r"|医药品|pharma"
CARGO["project"] += r"|项目货"
CARGO["hazardous"] += r"|危险货物|dangerous goods"
GROUP_PREFIX = (
    r"(?:按|各|每个|分|哪些|哪个|哪家|哪条|\bby\s+|\bper\s+|\bwhich\s+|\btop\s+(?:\d+\s+)?)[ \t]*"
)
PATTERNS = {key: re.compile(value, re.I) for key, value in METRICS.items()}
QUOTED = re.compile(
    r"""(客户|承运人|航司|船公司|往来方|供应商|customer|client|carrier|party|supplier)\s*[：:]?\s*["“「]([^"”」]{1,160})["”」]""",
    re.I,
)


def measure(text):
    count_requested = re.search(
        r"票量|票数|单票数|业务量|货量|几票|多少(?:张|个|笔)?(?:票|单|业务)|shipment volume|job count|how many (?:jobs|shipments)",
        text,
        re.I,
    )
    # Resolve overlaps by the longest explicit phrase ("quoted gross profit"
    # precedes "gross profit"). Keep two non-overlapping measures ambiguous.
    candidates = [
        (m.start() - m.end(), i, m.start(), m.end(), key)
        for i, (key, matcher) in enumerate(PATTERNS.items())
        for m in matcher.finditer(text)
    ]
    covered = bytearray(len(text))
    found = []
    for _, _, start, end, key in sorted(candidates):
        if any(covered[start:end]):
            continue
        covered[start:end] = b"1" * (end - start)
        key = period_key(key, text)
        if key not in found:
            found.append(key)
    if len(found) > 1 and "volume.jobs" in found and not count_requested:
        found.remove("volume.jobs")
    return found


def matching(options, text):
    return [key for key, pattern in options.items() if re.search(pattern, text, re.I)]


def group(text):
    return matching({k: GROUP_PREFIX + "(?:" + v + ")" for k, v in GROUPS.items()}, text)

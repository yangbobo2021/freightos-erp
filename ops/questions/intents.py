# SPDX-FileCopyrightText: 2026 yangbobo2021
"""The report vocabulary is an allow-list. No expression gets executed as a query."""

import re

from ..movement import Category, Direction, Mode
from .finance import ACTIVITY, period_key


def missing(zh, en):
    return (
        rf"(?:有)?(?:多少票|几票|哪些(?:单票|业务|货物)?)?(?:货)?(?:已)?签收(?:后|了|的单票|的货)?(?:但|却)?(?:仍|还)?"
        rf"(?:尚未录入?|没有录入?|没录入?|没登记|未录入?|未登记|漏录|缺少|缺){zh}(?:费用|服务费)?(?:的)?(?:业务)?(?:票数|多少票|几票)?"
        rf"|(?:how many |which )?delivered (?:jobs|shipments) (?:are )?(?:still )?(?:missing|have no|lack) (?:{en})(?: charges?)?"
    )


def sea_schedule():
    """Requests for vessel performance have a booking denominator, unlike job performance."""
    zh = r"(?:海运(?:船期|订舱船期|实船)?|船期|实船)"
    en = r"(?:ocean|sea)(?: schedule)? "
    terms = {
        "arr_original": rf"(?:海运)?船期准点率|{en}(?:reliability|punctuality)",
        "changed": rf"{zh}(?:与原订不同|变更数|改期数)|{en}(?:changed schedules?|schedule changes)",
        "pending": rf"{zh}(?:与最近确认不符|计划待确认)|{en}plans? awaiting confirmation",
    }
    for side, phase, event in (
        ("arr", "(?:抵港|到港)", "arrival"),
        ("dep", "(?:离港|开航)", "departure"),
    ):
        terms[side + "_missing"] = (
            rf"{zh}(?:逾期缺|逾期未收){phase}回执|{en}overdue {event} evidence"
        )
        for basis, ref, english in (
            ("original", "(?:原订|原定|首次确认)", "original"),
            ("current", "(?:当前|最新)(?:计划)?", "(?:current|latest)"),
        ):
            start = rf"{zh}(?:按|较)?{ref}(?:的)?"
            terms[side + "_" + basis] = (
                rf"{start}{phase}(?:准点率|准时率)|{en}{english} {event} punctuality"
            )
            terms[side + "_" + basis + "_delay"] = (
                rf"{start}(?:平均)?{phase}(?:平均)?延误(?:天数)?|{en}{english} (?:mean )?{event} delay"
            )
    return {"sailings." + k: v for k, v in terms.items()}


# Keep more specific measures above the natural-language defaults.
METRICS = {
    "modeluse.requests": r"模型(?:调用|请求)(?:次数|了?几次|了?多少次|数|量)|(?:多少次|几次)模型调用|(?<!failed )\bmodel requests?\b(?! (?:with|without))",
    "modeluse.returned": r"模型响应通过核对次数|validated model responses",
    "modeluse.failed": r"模型(?:处理|请求|调用)?失败(?:次数|了?几次|了?多少次)|failed model requests",
    "modeluse.restricted": r"模型授权变化次数|model requests with changed access",
    "modeluse.stale": r"模型来源变化次数|model requests with changed sources",
    "modeluse.pending": r"模型尚无结果次数|model requests without a recorded result",
    "modeluse.response_rate": r"模型响应通过率|model response validation rate",
    "intake.proofs": r"来件(?:已登|已登记|登记)(?:的)?签收凭单数|(?:从)?来件(?:中)?登记了?多少(?:份|张)签收凭单|receipts recorded from notices",
    "intake.assisted": r"采用模型读取的凭单数|receipts using model readings",
    "intake.corrected": r"人工更正的签收凭单数|receipts with corrections",
    "intake.handovers": r"来件完成交接数|handovers completed from notices",
    "intake.deliveries": r"来件完成末端签收票数|final deliveries from notices",
    "billflow.proof_pending": r"(?:承运)?回单签妥(?:后)?(?:仍|还)?(?:待|未|没)开(?:票|账)?(?:的)?(?:应收)?金额|unbilled (?:ar|receivables) after delivery by receipt",
    "intake.rerouted": r"承运通知改分差异数|notices on a different desk",
    "intake.originals": r"(?:统一收件|来件)(?:原件数|去重数|去重原件)|收到多少份原件|unique intake (?:sources?|documents?)",
    "intake.routed": r"来件(?:办理|分办)(?:数|量)|收件分办(?:数|量|情况)?|(?:办理|分办)了?多少(?:份|笔|条)?来件|intake (?:decisions?|registrations?|volume)",
    "intake.adoption": r"(?:来件|收件|分办)(?:分办)?(?:建议)?采纳率|intake (?:suggestion )?adoption rate",
    "intake.changed": r"(?:来件|收件|分办)(?:人工)?改选(?:数|量)?|(?:哪些|多少)(?:份|笔)?来件(?:被|由)?(?:人工)?改选了?|intake overrides?|overridden intake (?:suggestions?|registrations?)",
    "intake.manual": r"来件人工选择数|无建议(?:的)?来件(?:数|量)?|intake without (?:a |an )?suggestions?",
    "intake.adopted": r"按建议分办数|accepted intake suggestions?",
    "intake.waiting": r"待(?:处理|续办)(?:的)?来件(?:数|量)?|(?:哪些|多少)(?:份|笔)?来件(?:还|仍)?(?:待|要|需|需要)(?:处理|续办|跟进)|(?:pending|open) intake (?:items?|registrations?)",
    "intake.posted": r"来件应付入账数|intake payables posted",
    "intake.allocated": r"来件报付全额核销数|intake payments fully allocated",
    "intake.partial": r"来件报付部分核销数|intake payments partly allocated",
    "intake.reversed": r"来件报付全额冲回数|intake payments reversed",
    "contractcost.variance": r"(?:承运)?合同采购(?:成本)?(?:偏差|差额|差异)|(?:carrier )?contract (?:purchase|buy) variance",
    "contractcost.planned": r"(?:承运)?合同采购(?:预估|估算)(?:额|金额)?|(?:estimated|planned) contract (?:purchases?|buy)",
    "contractcost.actual": r"(?:承运)?合同采购(?:实际|已开账|已出账)(?:额|金额)?|billed contract purchases?",
    "contractcost.unmatched": r"(?:承运)?合同采购(?:待关联|未关联|未匹配)(?:额|金额)?|unmatched contract purchases?",
    "contractcost.outstanding": r"(?:承运)?合同采购(?:未付|应付余额|未清)(?:额|金额)?|outstanding contract purchases?",
    **ACTIVITY,
    "feecheck.missing_ar": missing("应收", r"AR|receivables?"),
    "feecheck.missing_ap": missing("应付", r"AP|payables?"),
    "feecheck.gaps": r"(?:有)?(?:多少票|几票|哪些单票)?(?:已)?签收(?:后)?(?:未录费用|没有费用记录|漏录费用|缺费|计费缺项|没录费用)(?:的)?(?:票数|几票|多少票)?|计费待核票数|(?:how many |which )?(?:delivered )?(?:jobs|shipments) (?:have|with) billing gaps",
    "feecheck.ready_pct": r"(?:计费)?双侧留痕率|share with both sides documented",
    "feecheck.both_missing": r"(?:有)?(?:多少票|几票)?(?:已签收|签收后)?(?:应收应付|收付)(?:都没录|均缺|都缺)(?:票数|几票|多少票)?|(?:how many )?(?:delivered )?(?:jobs|shipments) (?:are )?missing both (?:ar and ap|ap and ar)",
    "feecheck.expenses_only": r"(?:有)?(?:多少票|几票)?(?:已签收|签收后)?有(?:成本|应付)(?:却|但)?(?:缺|没录|没有)应收(?:票数|几票|多少票)?|(?:jobs|shipments) with ap charges but no ar basis",
    "feecheck.wait_days": r"缺费(?:平均)?(?:等待|等了)(?:多少天|几天|天数)|days since delivery for billing gaps",
    "feecheck.review": r"计费依据待复核票数|jobs awaiting billing basis review",
    "feecheck.stale": r"计费依据失效票数|jobs with an out.of.date billing basis",
    "feecheck.combined": r"并票计费票数|jobs billed on another shipment",
    "feecheck.blocked": r"缺费限制结案票数|open jobs blocked by missing charges",
    "feecheck.closed_gap": r"已结案待核计费票数|closed jobs with billing gaps",
    "billflow.gross": r"当前应收含预估|current gross ar including estimates",
    "billflow.unbilled_jobs": r"(?:有)?(?:多少|几)票(?:货)?(?:已)?签收(?:后|了)?(?:但|却)?(?:仍|还)?(?:没有|没|未|待)开(?:票|账|单)|(?:已)?签收(?:后)?(?:但)?(?:还|仍)?(?:未|待|没)开(?:账|票|单)(?:的)?(?:业务)?(?:票数|多少票|几票)|(?:how many )?delivered (?:jobs|shipments) (?:are )?(?:still )?(?:unbilled|awaiting billing)",
    "billflow.wait_days": r"(?:签收(?:后|到)?(?:未|待)开(?:账|票)?|待开)(?:应收)?(?:平均)?(?:等待|等了|已等)?(?:天数|几天|多少天|多久)|(?:average )?days awaiting billing",
    "billflow.billed_pct": r"签收(?:后)?(?:应收)?(?:开立|开票|开账)率|billing rate after delivery",
    "billflow.review": r"签收(?:后)?(?:应收)?待复核(?:应收)?(?:金额)?|delivered ar in review",
    "billflow.draft": r"签收(?:后)?(?:应收)?草稿(?:中的?)?(?:应收)?金额|delivered ar in draft",
    "billflow.returned": r"签收(?:后)?(?:应收)?退回(?:修改)?(?:应收)?金额|delivered ar returned",
    "billflow.unassigned": r"签收(?:后)?未制单(?:的)?(?:应收)?(?:金额)?|delivered ar pending preparation",
    "billflow.to_issue": r"签收(?:至|到)开(?:账|票)(?:平均)?(?:天数|几天|多久|时长)|delivery to issue days",
    "billflow.to_record": r"签收(?:至|到)(?:实际)?(?:登记|入账)(?:平均)?(?:天数|几天|多久|时长)|delivery to posting days",
    "billflow.entry_delay": r"开账(?:至|到)(?:实际)?登记(?:平均)?(?:天数|几天|多久|时长)|issue to posting days",
    "billflow.unbilled": r"(?:应收)?(?:已)?签收(?:的货|货物)?(?:后|了)?(?:但|却)?(?:还|仍)?(?:没有|没|未|待)开(?:票|账|单|(?=的?(?:应收|金额|货款)))(?:的)?(?:应收)?(?:金额|货款)?|已签收(?:的)?应收(?:还|仍)?(?:没有|没|未|待)开(?:票|账|单)|(?:delivered (?:and )?unbilled|unbilled (?:after|on) delivery)(?: ar| receivables?)?|unbilled (?:ar|receivables?) (?:on|for) delivered (?:jobs|shipments)",
    "advice.settled": r"(?:建议|智能|AI)(?:的)?费用结清率|AI charge settlement rate",
    "advice.preparations": r"签收制单方案数|delivered (?:ar|receivable) proposals?",
    "advice.prepared_lines": r"(?:AI|智能|建议)制单原始行数|original lines drafted from advice",
    "advice.original_postings": r"(?:AI|智能|建议)制单(?:已)?入账行数|advice lines posted",
    "advice.posted_share": r"(?:AI|智能|建议)制单(?:的)?(?:原始行)?入账率|advice line posting rate",
    "advice.withdrawn": r"已撤回(?:的)?(?:建议|方案)|撤回方案数量|withdrawn (?:plans?|decisions?)",
    "advice.revised": r"已修订(?:的)?(?:建议|方案)|修订方案数量|revised (?:plans?|decisions?)",
    "advice.won": r"(?:建议|智能|AI)成交报价|(?:AI|decision) quotes won",
    "advice.conversion": r"(?:建议|智能|AI)(?:报价)?转化率|(?:AI|decision) quote conversion",
    "advice.met": r"主管评为达到预期|met supervisor expectations",
    "advice.completed": r"已办结的智能跟进|completed AI follow.ups",
    "advice.adoption": r"建议采纳率|采纳率|adoption rate",
    "advice.overridden": r"人工改选|推翻建议|overrides?",
    "advice.useful": r"经办认可率|staff usefulness|建议有效率|usefulness",
    "advice.plans": r"建议数|方案数|decision count|plan count",
    "advice.payouts": r"智能付款申请|payment proposals?",
    "quotes.reviewed": r"已审核(?:的)?报价|reviewed quotes?",
    "quotes.unissued": r"待出具(?:的)?报价|unissued quotes?",
    "quotes.declined": r"内部退回(?:的)?报价|internally (?:declined|rejected) quotes?",
    "quotes.source_hold": r"(?:因)?补件暂停(?:的)?报价|quotes? (?:on hold|paused) for documents",
    "quotes.revision": r"(?:要求|需要|请求)改价(?:的)?报价|quote revision requests?",
    "quotes.expired": r"(?:过期|失效)(?:未成交)?(?:的)?报价|expired quotes?",
    "quotes.turnaround": r"报价(?:的)?平均成交(?:用时|耗时)|quote turnaround",
    "quotes.hours": r"报价(?:的)?(?:平均)?(?:审[批核]|复核)(?:平均)?(?:用时|耗时|多久)|平均审[批核]报价(?:用时|耗时|多久)|quote review (?:take|time|duration)|average quote approval time",
    "quotes.handover": r"(?:客户)?(?:已)?同意(?:但)?(?:待|还未|未)转单(?:的)?报价|报价(?:已)?同意待转单|approved quotes? awaiting conversion",
    "quotes.client_declined": r"客户(?:已)?(?:拒绝|拒收|婉拒)(?:的)?报价|(?:被)?客户拒绝的?报价数|报价(?:被)?客户拒绝|quotes? (?:declined|rejected) by (?:the )?(?:customer|client)",
    "quotes.conversion": r"报价转化率?|报价成交率?|成交转化|转化率|(?:quote )?conversion",
    "quotes.accepted": r"成交报价|成交单数|accepted quotes?|quotes? won",
    "quotes.offers": r"报价量|报价数|多少(?:个|份)?报价|quotes? (?:volume|count)|how many quotes",
    "cases.active": r"(?:未结|未完结|未办结|在办|未完成)(?:的)?(?:客服|服务)?工单|open (?:service )?cases?",
    "cases.overdue": r"(?:逾期|过期)(?:未结|未办结)?(?:的)?(?:客服|服务)?工单|(?:客服|服务)?工单(?:已)?逾期|overdue (?:open )?(?:service )?cases?",
    "cases.unassigned": r"(?:未分派|无人负责)(?:的)?(?:客服|服务)?工单|unassigned (?:service )?cases?",
    "cases.completed": r"已办结(?:的)?(?:客服|服务)?工单|completed (?:service )?cases?",
    "cases.customer_wait": r"(?:等|待|等待)客户处理(?:的)?(?:客服|服务)?工单|(?:service )?cases? (?:waiting for|awaiting) (?:the )?customer",
    "cases.office_wait": r"待内部处理(?:的)?(?:客服|服务)?工单|(?:service )?cases? with (?:the )?forwarder",
    "cases.originals": r"(?:等|待|等待)客户(?:交件|提交原件|补交原件)(?:的)?(?:客服|服务)?工单|(?:service )?cases? awaiting (?:originals?|files?)",
    "cases.check": r"待核收或确认单证(?:的)?工单|pending case file checks?",
    "cases.unreturned": r"(?:门户)?(?:未首复|未回复)(?:的)?(?:客服|服务)?工单|unanswered (?:portal |service )?cases?",
    "cases.response": r"(?:门户|客服|服务工单|工单)(?:的)?(?:平均)?(?:首复|首次回复|首次回应)(?:平均)?(?:用时|时长|时间|耗时)|(?:average )?(?:case|portal) (?:first reply|response) time",
    "cases.resolution": r"(?:客服|服务)?工单(?:的)?(?:平均)?办结(?:用时|时长|耗时)|(?:average )?case (?:resolution|completion) time",
    "cases.punctual": r"(?:客服|服务)?工单(?:的)?(?:原期|按期|按时)办结率|(?:service )?cases? completed (?:on time|by original due date)",
    "cases.corrective": r"(?:客服|服务)?工单(?:的)?(?:文件|原件)?退补次数|case file (?:corrections?|returns?)",
    "cases.rework": r"(?:客服|服务)?工单(?:的)?(?:交付)?返工次数|case rework requests?",
    "cases.handovers": r"(?:客服|服务)?工单(?:的)?(?:任务)?改派次数|case reassignments?",
    "cases.total": r"(?:客服|服务)?工单(?:数|量|总数)|多少(?:张|个)?(?:客服|服务)?工单|(?:service )?case count",
    "tasks.tasks": r"任务(?:量|数)|task count",
    "tasks.finished": r"已完成(?:的)?任务|完成(?:了)?多少(?:个|项)?任务|completed tasks?",
    "tasks.late_days": r"(?:待办|任务)平均逾期天数|average days overdue per task",
    "tasks.urgent": r"(?:待处理|未完成)紧急(?:任务|项|待办)|urgent open tasks?",
    "tasks.elapsed": r"(?:任务|待办)(?:的)?平均(?:处理)?(?:用时|耗时|花多久|花多少时间|要多久)|平均(?:处理|完成)(?:任务|待办)(?:用时|耗时|多久)|average task (?:duration|handling time)",
    "tasks.overdue": r"(?:任务|待办)(?:已经|已)?(?:逾期|过期)|过期(?:的)?(?:任务|待办)|(?:tasks|work items) (?:are )?(?:late|overdue)|逾期(?:的)?(?:任务|待办)|overdue (?:tasks|work)",
    "tasks.pending": r"未完成(?:的)?(?:任务|待办)|open tasks|pending tasks",
    "tasks.ontime": r"任务按时|task punctuality",
    "tasks.unassigned": r"未分派(?:的)?(?:任务|待办)|无人负责的?待办|未分配任务|unassigned tasks",
    "air.pieces": r"空运订舱(?:登记)?件数|air booking pieces",
    "air.kg": r"空运订舱(?:登记)?毛重|air booking (?:gross )?weight",
    "air.response": r"(?:空运|航空)订舱(?:平均)?(?:回复|响应|回执)登记(?:用时|耗时|时长|间隔)|air booking (?:reply |response )?(?:logging|registration) (?:time|interval)",
    "air.actual_response": r"(?:空运|航空)订舱(?:平均)?(?:实际)?(?:回复|答复|响应|首复)(?:平均)?(?:用时|耗时|时间|时长|多久|几小时)|air booking (?:actual )?(?:reply|response) time",
    "air.time_coverage": r"(?:空运|航空)订舱(?:回复|响应|答复)时刻(?:齐备率|完整率)|air booking (?:response )?time coverage",
    "air.untimed": r"(?:空运|航空)订舱(?:响应|答复|回复)时刻(?:缺失|不全)(?:批次|数)?|air bookings? (?:with )?missing response times?",
    "air.flagged": r"(?:空运|航空)订舱曾触发复核(?:的)?(?:批次|数)?|air bookings? flagged for review",
    "air.review": r"(?:空运|航空)订舱待复核(?:的)?(?:批次|数)?|air bookings? (?:awaiting|pending) review",
    "air.rebooked": r"(?:空运|航空)订舱(?:曾)?改配(?:的)?(?:批次|数)?|rebooked air (?:lots?|bookings?)",
    "air.original_ontime": r"(?:空运|航空)(?:订舱)?(?:原订|原定|首次确认)(?:到达|抵达)准点率|air (?:booking )?(?:original arrival punctuality|on.time vs first confirmation)",
    "air.original_delay": r"(?:空运|航空)(?:订舱)?(?:原订|原定|首次确认)(?:平均)?(?:到达|抵达)(?:平均)?延误(?:分钟|时间|时长)?|air (?:booking )?(?:original arrival delay|delay vs first confirmation)",
    "air.rejected": r"(?:空运|航空)(?:订舱)?(?:已)?(?:拒舱|被拒)|rejected air bookings?",
    "air.waiting": r"(?:空运|航空)订舱(?:还在|还)?(?:等|待|未)确认|待确认(?:的)?空运订舱|pending air bookings?",
    "air.confirmed": r"(?:空运|航空)订舱确认率|air (?:booking )?confirmation rate",
    "air.orders": r"(?:空运|航空)订舱(?:数|量)?|air bookings?",
    "flights.carried": r"(?:航司|航空公司|空运|航班)?实际承运(?:单票数|票数|多少票|几票)|航司承运(?:单票数|票数|多少票|几票)|(?:airline )?(?:shipments?|jobs?) flown|flown (?:shipment|job) count",
    "flights.bookings": r"(?:航司|航班)订舱批次(?:数)?|flight booking lots?",
    "flights.pieces": r"航段(?:承运)?件数|flown pieces",
    "flights.first_pieces": r"首程(?:承运)?件数|first.leg pieces",
    "flights.planned_kg": r"航段(?:计划|配载)毛重|planned (?:flight|leg) weight",
    "flights.kg": r"(?:航段|航司|航班)(?:实际)?(?:承运)?毛重|flight leg weight|flown weight",
    "flights.first_kg": r"首程毛重|first.leg gross weight",
    "flights.dep_delay": r"航班(?:平均)?起飞延误|flight departure delay",
    "flights.arr_delay": r"航班(?:平均)?到达延误|flight arrival delay",
    "flights.dep_ontime": r"航班(?:起飞|起运|离港)准点率?|flight departure punctuality",
    "flights.airborne": r"(?:已|实际)起飞(?:的)?航班(?:数|量)?|航班(?:已|实际)起飞|flights? (?:that )?(?:took off|airborne)|airborne flights?",
    "flights.arr_ontime": r"航班(?:到达)?准点率?|flight arrival punctuality",
    "flights.flights": r"航班数|多少(?:个)?航班|flight count|how many flights",
    "forward.watch": r"(?:哪些|多少票?|几票)?(?:待履行的?)?(?:海运)?订舱(?:需要?|要|应该|应)?(?:优先|重点|先)跟进|(?:优先|重点|先)跟进的?(?:海运)?订舱|(?:sea|ocean) bookings? (?:that )?(?:(?:need|needing|require) )?(?:priority |urgent )?(?:attention|follow.up)(?: first)?|priority (?:sea|ocean) bookings?",
    "forward.slow": r"(?:海运)?订舱(?:久候|迟迟未收[到]?)(?:首次|初次)?(?:回执|回复)|久候(?:首次|初次)?回执(?:的(?:海运)?订舱)?|slow (?:first|initial) (?:sea booking |ocean booking )?(?:replies|responses)|(?:sea|ocean) bookings? with slow (?:first|initial) repl(?:y|ies)",
    "forward.near": r"(?:快到|临近|接近)截点(?:待确认|未确认)?(?:的)?(?:海运)?订舱|(?:海运)?订舱(?:快到|临近|接近)截点|(?:sea|ocean) bookings? (?:approaching|near) (?:the )?cut.off",
    "forward.revision": r"(?:海运)?订舱变更待核|变更待核的?(?:海运)?订舱|(?:sea|ocean) booking changes to review",
    "forward.change": r"(?:需|待|需要)补正的?(?:海运)?订舱|(?:海运)?订舱(?:仍|还)?(?:需|待|需要)补正|(?:sea|ocean) bookings? needing (?:changes|updates)",
    "forward.history": r"(?:待履行的?)?(?:海运)?订舱(?:的)?历史(?:首次)?接受率|(?:海运)?历史首次接受率|(?:historical|reference) (?:sea |ocean )?booking acceptance(?: rate)?",
    "forward.confirmed": r"(?:海运)?订舱确认待启运|(?:已)?确认待启运的?(?:海运)?订舱|confirmed (?:sea|ocean) bookings? awaiting departure",
    "forward.bookings": r"(?:海运)?待履行(?:的)?(?:海运)?订舱(?:数|量)?|(?:尚)?未履行的?(?:海运)?订舱|(?:unfulfilled|outstanding) (?:sea|ocean) bookings?|\bforward book\b",
    **sea_schedule(),
    "ocean.first_response": r"海运订舱(?:平均)?首次(?:响应|回复|回执)(?:平均)?(?:用时|时长|耗时|时间|多久|几小时)?|(?:average )?(?:sea|ocean) booking first (?:response|reply) time",
    "ocean.converted": r"(?:海运)?订舱(?:曾获确认比例|最终获确认比例|曾获确认率|转化率)|(?:sea|ocean) booking conversion(?: rate)?|(?:sea|ocean) bookings? ever confirmed",
    "ocean.rejected": r"海运订舱首次(?:拒绝|被拒)|首次拒绝(?:的)?海运订舱|(?:sea|ocean) bookings? rejected on first request",
    "ocean.booking": r"海运订舱数|海运订舱单量|(?:sea|ocean) booking count",
    "ocean.manual_share": r"海运订舱人工提交(?:占比|比例|率)|(?:sea|ocean) booking manual submission (?:share|rate)",
    "ocean.manual_reply": r"海运订舱人工回复(?:占比|比例|率)|(?:sea|ocean) booking manual reply (?:share|rate)",
    "ocean.auto_reply": r"海运订舱自动回复(?:占比|比例|率)|(?:sea|ocean) booking automated reply (?:share|rate)",
    "ocean.automation": r"海运订舱自动提交比例|(?:sea|ocean) booking automation rate",
    "ocean.awaiting": r"海运订舱(?:还在|在|还|仍)?(?:等|等着|等待|待|未收到)回执|待回执(?:的)?海运订舱|(?:sea|ocean) bookings? awaiting (?:a )?(?:reply|response)",
    "ocean.acceptance": r"海运订舱首次(?:确认|成功|接受)率|(?:sea|ocean) booking (?:first )?acceptance(?: rate)?|海运订舱(?:成功|接受)率|ocean booking acceptance",
    "ocean.requests": r"海运订舱(?:申请量?|数|量)?|ocean bookings?",
    "porttime.empty": r"提离至还箱|平均还箱用时|collection to empty return",
    "porttime.returning": r"已提待还|已提未还|awaiting (?:empty )?return",
    "porttime.unloading": r"已到港待卸|到港未卸|awaiting discharge",
    "porttime.collecting": r"已卸待提|已卸(?:船)?(?:还)?未提|discharged (?:and )?(?:awaiting|pending) (?:collection|pickup)",
    "porttime.terminal": r"码头滞留|terminal dwell",
    "carriage.orders": r"承运委托数|carrier order count",
    "carriage.overdue": r"逾期未完成(?:的)?承运委托|overdue carrier orders",
    "carriage.ontime": r"承运交接准时率|handover punctuality",
    "carriage.issues": r"承运异常|carrier incidents",
    "service.undelivered": r"(?:多少票|几票|哪些单票)?未交付结案(?:的)?(?:票数|票量|单票)?|(?:jobs?|shipments?) closed without delivery",
    "service.delivery_review": r"交付件数待核(?:票数|的票)?|(?:还有|有)?(?:多少票|几票)交付件数(?:待核|未核准)|delivery quantit(?:y|ies) pending|shipments? (?:awaiting|pending) delivery (?:review|approval)",
    "service.reduced": r"核准减量票数|(?:核准)?短少交付票数|jobs reduced|shipments? with reduced delivery quantit(?:y|ies)",
    "service.shortfall": r"(?:核准|确认|批准)(?:交付)?减量(?:了)?(?:件数|多少件|几件)|核准短少件数|approved (?:quantity )?reduction(?: in pieces)?|approved shortfall",
    "service.signed_pieces": r"(?:实际|累计)签收(?:了)?(?:件数|多少件|几件)|(?:有)?多少件(?:货)?已签收|(?:how many )?(?:pieces (?:were )?signed for|signed pieces)",
    "service.unquantified": r"缺签收件数(?:票数|的票)?|(?:多少票|几票)已签收但(?:没记|缺少)件数|(?:jobs|shipments) without signed quantit(?:y|ies)",
    "service.no_plan": r"未关联集运(?:的)?(?:票数|票量)?|unconsolidated jobs",
    "service.open_dwell": r"仍待签收天数|days awaiting delivery",
    "service.awaiting": r"已抵未签收|已(?:抵|到)港(?:但)?未签收|arrived but not delivered",
    "service.changed": r"曾改期(?:票数|票量)?|改过期(?:的)?票数|rescheduled shipments",
    "service.dep_delay": r"平均离港延误|平均出发延误|departure delay",
    "service.current_etd_hit": r"(?:最新|当前)(?:计划)?(?:算的)?(?:离港|出发|启运)准点率|current departure punctuality|on.time (?:vs|against) latest etd",
    "service.current_eta_hit": r"(?:最新|当前)(?:计划)?(?:算的)?(?:到达|抵港|到港)?准点率|on.time (?:vs|against) latest eta|(?:最新|当前)(?:到达)?准点率|current arrival punctuality",
    "service.etd_hit": r"出发准点率|离港准点率|departure punctuality",
    "service.eta_hit": r"准点率|准时率|on.time (?:arrival|rate)|punctuality",
    "service.arr_delay": r"平均(?:抵港|到港)延误|平均延误到达|到达延误|平均晚到|arrival delay",
    "service.dwell": r"滞留天数|dwell time",
    "volume.missing_cbm": r"(?:几票|多少票|票数)?(?:缺(?:少)?|没填|未填|未登记)体积|missing (?:cbm|volume)",
    "volume.missing_pieces": r"(?:几票|多少票|票数)?(?:缺(?:少)?|没填|未填|未登记)件数|missing (?:package count|pieces)",
    "volume.complete": r"件重(?:尺|资料)?完整率|cargo data completeness",
    "volume.departed": r"已(?:离港|启运|出发)(?:票数|票量)|departed (?:jobs|shipments)",
    "volume.planned": r"计划(?:箱量|箱数|集装箱数)|planned container (?:count|volume)",
    "volume.masters": r"集运(?:数量|数)|consolidation count",
    "volume.accounts": r"(?:服务)?客户(?:数量|数)|多少(?:家|位|个)?客户|\b(?:distinct customers?|customer count)",
    "volume.direct": r"直单(?:数|票数|票量)|direct (?:shipments?|jobs)",
    "volume.missing_kg": r"(?:几票|多少票|票数)?(?:没(?:有)?|未)(?:填|登记|录入|提供)?(?:总)?毛重|missing gross weight|gross weight missing|缺(?:少)?毛重|missing weight",
    "volume.kg": r"毛重|总重|gross weight",
    "volume.cbm": r"体积合计|体积一共|多少(?:立)?方|总方数|total cubic volume|总体积|体积汇总|cubic met(?:res|ers)|\bcbm\b",
    "volume.pieces": r"件数|总件数|pieces|package count",
    "volume.teu": r"标准箱|\bteus?\b",
    "volume.actual": r"登记实箱|登记(?:实)?箱数|实箱量|实际箱量|actual container count",
    "volume.delivered": r"(?:已)?签收(?:了)?(?:票数|票量|几票|多少票)|delivered (?:jobs|shipments)|签收票量|已签收票数|deliveries",
    "volume.jobs": r"\bhow many (?:(?:ocean|sea|air|rail|road|river|parcel|multimodal)(?: freight)? )?(?:imports?|exports?|jobs|shipments)\b|\b(?:imports|exports) by\b|(?:有|做了|走了|出运了)多少(?:单|票)|票量|票数|单票数?|业务量|货量|多少(?:张|个|笔)?(?:票|单|业务)|几票|shipment volume|job count|how many (?:jobs|shipments)|\bshipments?\b",
    "profit.estimated_cost": r"待开净成本|unbilled net costs?",
    "profit.estimated_revenue": r"待开净收入|unbilled net revenue",
    "profit.billed_cost": r"已开净成本|billed net costs?",
    "profit.billed_revenue": r"已开净收入|billed net revenue",
    "profit.profit_delta": r"毛利较报价|报价毛利差额|profit vs quote",
    "profit.quoted_buy": r"报价买价|quoted buy",
    "profit.quoted_sell": r"报价售价|quoted sales",
    "profit.quoted_profit": r"报价(?:业务)?毛利|quoted (?:gross )?profit",
    "profit.actual_profit": r"实际(?:业务)?毛利|实际利润|actual (?:gross )?profit",
    "profit.actual_margin_pct": r"实际(?:业务)?毛利率|实际利润率|actual (?:gross |profit )?margin",
    "profit.actual_jobs": r"可核实毛利票数|jobs with actual profit",
    "profit.incomplete_jobs": r"实际毛利待核票数|jobs awaiting actual profit",
    "profit.margin_pct": r"利润率|业务毛利率|gross (?:profit )?margin|margin rate|毛利率|margin (?:%|percentage|ratio)|profit margin",
    "profit.estimated_profit": r"(?:未|待)开(?:账|票)?毛利|\bunbilled profit",
    "profit.billed_profit": r"已开账毛利|实开毛利|\bbilled profit",
    "profit.negative": r"多少票(?:是)?亏损|亏损(?:了)?(?:多少|几)票|多少(?:单|票)(?:业务)?亏损|loss.making shipments?|亏损票数|亏损单量|loss.making jobs",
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
    "model_purpose": r"调用目的|request purpose",
    "model_status": r"响应状态|response status",
    "model_scope": r"提交范围|data shared",
    "model_version": r"模型版本|model version",
    "intake_route": r"办理用途|分办用途|chosen workflows?",
    "intake_current": r"当前用途|current workflows?",
    "intake_hint": r"建议用途|suggested workflows?",
    "intake_progress": r"办理进度|processing status",
    "intake_medium": r"原件形式|source format",
    "selection": r"选择结果|decision(?! engine)",
    "contract": r"承运合同|carrier contracts?",
    "attention": r"跟进建议|follow.up status",
    "history_size": r"历史样本(?:数|量)?|reference size",
    "booked_by": r"订舱方|booking party",
    "fee_gap": r"计费缺项|billing gaps?",
    "ar_basis": r"应收依据|ar basis",
    "ap_basis": r"应付依据|ap basis",
    "billing_phase": r"制单进度|开账进度|billing phase",
    "bill_run": r"制单批次|billing runs?(?! date)",
    "wait_bucket": r"签收待开时长|待开时长|wait after delivery",
    "preparer": r"制单人|preparers?",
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
    "vessel": r"船名|vessels?\b",
    "voyage": r"航次|voyages?\b",
    "leg": r"航段类型|leg type",
    "consol": r"集运|consolidation",
    "aircraft": r"机型|aircraft",
    "office": r"公司或分支|分支|office",
}
BY = {
    "requested": r"按调用发起日|by request date",
    "registered": r"按分办登记日|by intake registration date",
    "run": r"按批次制单日|by billing run date",
    "effective": r"(?:按|改回|换回|改成|换成)(?:凭证)?生效日|按凭证日期|by (?:effective|voucher) date",
    "issued": r"按开账日|by (?:invoice|issue) date",
    "created": r"按(?:开单|创建|建单|费用登记|费用创建|预估录入)日|by charge (?:entry|creation) date|by creat(?:ion|ed) date",
    "etd": r"按(?:预计离港|(?:当前)?计划离港|ETD)|by (?:current )?ETD",
    "eta": r"按(?:预计到达|(?:当前)?计划(?:到达|到港|抵港)|ETA)|by (?:current )?ETA",
    "original_eta": r"按原[订定](?:抵港日|到港日|ETA)|by original ETA",
    "original_etd": r"按原[订定](?:离港日|ETD)|by original ETD",
    "arrival": r"按实船(?:抵港|到港)|by actual vessel arrival",
    "departure": r"按实船离港|by actual vessel departure",
    "depart": r"按实际(?:离港|出发|起飞)|by actual departure",
    "applied": r"按(?:实际)?申请日|by (?:actual )?request date",
    "answered": r"按(?:实际)?(?:首次|首)?(?:回执|答复|回复|复)日|by (?:first )?(?:response|reply) date",
    "plan": r"按计划起飞日|by scheduled departure",
    "arrive": r"按实际(?:到港|到达|抵港)|by actual arrival",
    "deliver": r"(?:按|换成|改为|改看|改成)签收日|by delivery date",
    "resolved": r"按(?:结论|工单办结)日|by resolution date",
    "due": r"按(?:账单)?到期日|by due date|按工单跟进日|by case due date",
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
    r"""(客户|承运人|航司|船公司|往来方|供应商|负责人|经办人|团队|船名|航次|vessel|voyage|customer|client|carrier|party|supplier|owner|team)\s*[：:]?\s*["“「]([^"”」]{1,160})["”」]""",
    re.I,
)


def spans(text):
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
    return found, covered


def measure(text):
    return spans(text)[0]


def residual(text):
    _, covered = spans(text)
    return "".join(" " if omit else char for char, omit in zip(text, covered, strict=True))


def matching(options, text):
    return [key for key, pattern in options.items() if re.search(pattern, text, re.I)]


def group(text):
    return matching({k: GROUP_PREFIX + "(?:" + v + ")" for k, v in GROUPS.items()}, text)

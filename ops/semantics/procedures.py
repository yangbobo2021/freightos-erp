# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read-only definitions. An entry point never grants authority to act."""

from dataclasses import dataclass
from functools import lru_cache
from types import MappingProxyType

from ..foundation.roles import COMMERCIAL, DESK, FINANCE, LEADS, SALES
from . import rfq
from .catalogue import SUBJECTS, allowed
from .fields import UNITS, label
from .indicators import available

SERVICE_BASIS = (
    "按单票比较全程节点与计划。原计划取最初集运日期，空运建档后以全量确认的最后一批为最新计划。缺少实际或对应计划时不计其准点率。|"
    "Compare milestones with the original master schedule and current dates. Air files use the final batch once all space is confirmed. Rates require both an actual and the relevant plan."
)


@dataclass(frozen=True)
class Definition:
    key: str
    subject: str
    title: str
    meaning: str
    step: str = ""
    aliases: tuple = ()
    to: str = ""
    roles: tuple = ()
    operators: tuple = ()
    source: str = ""

    @property
    def names(self):
        return (*self.title.split("|"), *self.aliases)

    def visible(self, role):
        return role in SUBJECTS[self.subject].roles and (not self.roles or role in self.roles)

    def public(self, role):
        subject = SUBJECTS[self.subject]
        return dict(
            key=self.key,
            subject=self.subject,
            title=self.title.split("|"),
            meaning=self.meaning.split("|"),
            step=(self.step or "|").split("|"),
            source=(self.source or subject.proof).split("|"),
            to=self.to or "/" + subject.route,
            restricted=bool(self.operators and role not in self.operators),
        )


ENQUIRY_EVIDENCE = "客户询价 · 来件核对、回价和报价进度|Enquiries · review, bids and offers"
PHASES = {
    key: Definition(
        "rfq." + key,
        "inbox",
        name,
        rfq.MEANINGS[key],
        rfq.STEPS.get(key, ""),
        to="/rfqs?stage=" + key,
        roles=DESK,
        operators=LEADS if key == "approval" else SALES if key not in rfq.CLOSED else (),
        source=ENQUIRY_EVIDENCE,
    )
    for key, name in rfq.STAGES.items()
}
ENQUIRIES = (
    Definition(
        "rfq.process",
        "inbox",
        "客户询价|Customer enquiry",
        "从客户第一次提出需求开始跟进。同一需求的补件、供应商回价和多版报价都关联到原询价。|Track a request from first contact. Amendments, supplier bids and alternative offers stay with that enquiry.",
        "在客户询价中登记来件、核对客户与运输要求，再比价、审批并出具报价。客户接受后核实委托并转单。|Record the request, verify the customer and shipment, compare costs and obtain approval. Issue the quote and verify acceptance and instructions before conversion.",
        ("询价流程", "询盘", "询价", "rfq", "enquiry", "inquiry"),
        "/rfqs",
        DESK,
        SALES,
    ),
    Definition(
        "rfq.stages",
        "inbox",
        "询价阶段|Enquiry stages",
        rfq.stage_list(),
        "可按阶段筛选询价，或选择一份询价核对当前阶段的原因。|Filter by stage or select an enquiry to check why it is in that stage.",
        ("询价状态", "rfq stages", "rfq statuses", "enquiry statuses", "inquiry stages"),
        "/rfqs",
        DESK,
        source=ENQUIRY_EVIDENCE,
    ),
    Definition(
        "rfq.first",
        "inbox",
        "首响|First response",
        "取对客联系记录、门户首次追问和首次出具报价中最早的时间。认领和内部核对不算首响。|Earliest recorded customer contact, portal question or issued quote. Claiming or reviewing an enquiry does not count.",
        "打开询价，核实沟通时间和对客凭据。|Open the enquiry and verify the contact time and evidence.",
        ("首次响应", "首次回复", "未首响", "first reply"),
        "/rfqs?scope=no_reply",
        DESK,
        SALES,
    ),
    Definition(
        "rfq.deadline",
        "inbox",
        "即将超时|Due soon",
        "取在办询价最近的待办时限。剩余时间进入这份询价的预警窗口就会提醒，超过时限则标为已超时。|The nearest outstanding deadline on an open enquiry is within its warning window. Past deadlines are overdue.",
        "核对负责人和最近时限，按首响、报价承诺、催回价或跟进要求处理。|Review ownership and the next deadline for response, quoting, supplier replies or follow-up.",
        ("询价超时", "预警窗口", "已超时", "询价时限"),
        "/rfqs?scope=soon",
        DESK,
    ),
    Definition(
        "rfq.unquoted",
        "inbox",
        "未首次报价|Not quoted",
        "在办且还没有向客户出具过报价。只要尚未出具，即使已经有报价草稿也会列入。|An open enquiry without an issued offer. A draft alone does not count as an issue.",
        "在客户询价中筛选未首次报价，再核对当前阶段和承诺时限。|Filter for unquoted enquiries and check the stage and promise.",
        ("未报价", "还没报价", "尚未报价", "unquoted"),
        "/rfqs?scope=no_quote",
        DESK,
    ),
    Definition(
        "rfq.win_rate",
        "inbox",
        "询价成交率|Enquiry win rate",
        rfq.WIN_RATE,
        "在询价复盘选择收件期间和分组，同时检查未决数量及流失原因。|Set receipt dates and grouping in the review. Check open cases and loss reasons.",
        ("询价转化率", "转化率", "成交率", "成单率", "conversion rate", "win rate"),
        "/rfqs?by=loss",
        SALES,
        source="客户询价 · 经营复盘|Enquiries · outcome review",
    ),
)

WORKFLOWS = (
    Definition(
        "quotes.review",
        "quotes",
        "报价审批|Quote approval",
        "主管或管理员可以审批当前版本的报价草稿。批准时须在有效期内，并核实当前方案和舱位条件。退回或亏损报价须填写意见。|A manager or administrator can review a current draft. Approval requires a valid offer, current terms and space checks. A rejection or loss-making quote needs a note.",
        "打开报价，检查有效期、采购成本与售价，再由有权限的主管复核。|Open Quotes, check validity, cost and price, then have a lead review the draft.",
        (
            "审批报价",
            "报价单审批",
            "报价待审批",
            "报价审核",
            "approve a quote",
            "approve the quote",
            "approve this quote",
            "quotation approval",
        ),
        operators=LEADS,
    ),
    Definition(
        "quotes.convert",
        "quotes",
        "成交转单|Quote conversion",
        "需要已审批且未过期的当前报价、有效客户和成交依据。委托已转单或归档时不能再次转单。|Conversion requires a current approved, unexpired quote, an active customer and evidence of acceptance. Converted or archived requests cannot be converted again.",
        "有客户门户订舱委托时从该委托核实转单，其他情况从报价核实客户接受依据。|Use the associated customer booking request when one is open. Otherwise verify acceptance on the quote.",
        ("报价转单", "报价转成单票", "报价转为单票", "convert a quote"),
        operators=SALES,
    ),
    Definition(
        "quotes.offer",
        "quotes",
        "报价|Quote",
        "按运输需求、运价、附加费和有效期拟定对客价格。同一询价可有多个方案或修订版。|A customer offer based on requirements, rates, surcharges and validity. One enquiry can have several alternatives or revisions.",
        "在报价中选择对应版本，核对成本、售价和有效期，通过审批后再出具。|Open the relevant version in Quotes, verify cost, price and validity, then obtain approval before issue.",
        ("报价单", "对客报价", "quotation"),
        operators=SALES,
    ),
    Definition(
        "shipments.job",
        "shipments",
        "单票|Shipment",
        "一票货代业务的操作档案，关联客户委托、运输、单证和费用。可由成交转单或直接委托建立。|The operational job file links customer instructions, transport, documents and charges. It can start from a converted quote or direct instructions.",
        "在单票中核对起讫地、运输方式、方向和责任人，再检查运输节点及签收凭据。|In Shipments, check route, mode, direction and owner, then milestones and delivery evidence.",
        ("建票", "单票档案", "job file", "shipment file"),
    ),
    Definition(
        "consols.group",
        "consols",
        "集运|Consolidation",
        "把共用主单和运输计划的多票业务关联起来，各票仍保留自己的客户、分单和要求。|A master document and schedule can cover multiple jobs. Each keeps its own customer, house document and requirements.",
        "打开集运核对主单、承运人和班次，再查看关联单票。|Check the master, carrier and service in Consolidations, then inspect linked jobs.",
        ("拼票", "集拼", "集运单", "consol"),
    ),
    Definition(
        "air.request",
        "air-bookings",
        "空运订舱|Air booking",
        "向航司申请舱位与航司确认是两个阶段。申请记录件数、重量、体积和申请凭据，确认需要航司回执。|A space request records pieces, weight, volume and a reference. Airline confirmation requires a separate response.",
        "从空运订舱核对空运档案、货量、申请号和确认号，再核查实际交运。|In Air bookings check the air file, load, request and confirmation references before recording carriage.",
        (
            "航空订舱",
            "航司订舱",
            "空运舱位",
            "air freight booking",
            "air cargo booking",
            "air bookings",
        ),
    ),
    Definition(
        "ocean.request",
        "ocean-bookings",
        "海运订舱|Ocean booking",
        "向船公司或代理申请舱位，承运人回复后核实确认或拒绝。申请变更和取消也需要跟进回执。|Request space from the carrier or agent. Verify confirmation or rejection and track replies to changes and cancellations.",
        "从海运订舱核对集运、箱型、舱位、申请版本和承运人订舱号。|In Ocean bookings check consolidation, equipment, slots, request revision and carrier reference.",
        (
            "海运订仓",
            "船公司订舱",
            "海运舱位",
            "sea booking",
            "ocean freight booking",
            "sea bookings",
            "ocean bookings",
        ),
    ),
    Definition(
        "legs.progress",
        "legs",
        "运输段|Transport leg",
        "一段起点到终点的运输。计划启运和到达时间与实际节点分别记录，实际节点需要相应凭据。|One movement between two locations. Planned departure and arrival are separate from actual events and their evidence.",
        "在单票的运输段中按顺序查看承运人、计划、实际时间和发运到达凭据。|Open the shipment legs in sequence to check the carrier, schedule, actual times and evidence.",
        ("运输节点", "运输环节", "运输计划", "运输状态", "transport milestone"),
        "/shipments",
    ),
    Definition(
        "documents.review",
        "documents",
        "单证核对|Document review",
        "识别结果是待核实的字段。必须对照原件核实内容，文件指纹可用于辨认版本。|Extracted fields need review against the original. The fingerprint identifies the file version.",
        "打开单证，核对所属单票、原件和识别字段，修正差异后再确认。|Open Documents and compare the job and extracted values with the original. Correct differences before confirmation.",
        (
            "核对单证",
            "单证识别",
            "单证审核",
            "单证",
            "文件指纹",
            "document extraction",
            "document verification",
            "documents",
        ),
    ),
    Definition(
        "charges.sides",
        "charges",
        "应收与应付|Receivables and payables",
        "应收是应向客户等往来方收取的款项，应付是应向供应商等往来方支付的款项。费用、账单和资金核销分开记录。|Receivables are due from counterparties such as customers. Payables are owed to suppliers or other parties. Charges, bills and allocations are separate records.",
        "在费用结算核对收付方向、往来方、币种和金额，再核对账单。|Check direction, party, currency and amount in Charges, then inspect the bill.",
        (
            "应收",
            "应付",
            "应收应付",
            "应收款",
            "应付款",
            "费用结算",
            "accounts payable",
            "accounts receivable",
            "ar and ap",
        ),
    ),
    Definition(
        "bills.review",
        "bills",
        "账单复核|Bill review",
        "制单后提交复核，由制单人以外的财务或主管审核。复核通过会按该版账单登记费用及账务，退回须给出原因。|A submitted bill needs a finance reviewer or lead other than its preparer. Approval posts charges and accounting entries for that edition. Returns need a reason.",
        "在业务账单中核对版本、费用、税额、币种和到期日，交给另一位有权复核的成员。|Verify edition, charges, tax, currency and due date in Bills and ask a different authorised member to review.",
        (
            "账单审批",
            "审批账单",
            "审核账单",
            "账单待复核",
            "账单待审批",
            "账单",
            "bill approval",
            "approve a bill",
            "invoice approval",
            "approve this bill",
        ),
        operators=FINANCE,
    ),
    Definition(
        "remittances.cash",
        "remittances",
        "收付款|Remittance",
        "记录实际收到或付出的资金，包括往来方、币种、日期和银行凭据。收到钱后还需核实要抵扣的未清费用。|A cash movement records party, currency, date and bank reference. Identify the outstanding charges to settle separately.",
        "在收付款中核对流水与未分配余额，再核实匹配的应收或应付。|Check the bank reference and unallocated balance in Remittances, then verify matching open items.",
        ("收付", "收款", "付款", "资金流水", "cash receipt"),
        operators=FINANCE,
    ),
    Definition(
        "payments.apply",
        "payments",
        "核销|Allocation",
        "把已登记的收付款分配到对应未清费用，减少未结余额。冲销针对已有核销，保留原始记录和原因。|Allocate a recorded cash movement to open charges to reduce outstanding balances. Reversal keeps the original allocation and its reason.",
        "从收付款核对往来方、方向、币种、可用余额及未清金额，复核分配明细后再确认。|In Remittances check party, direction, currency, available balance and open amount before confirming the allocation.",
        ("冲销", "账款核销", "payment allocation", "reversal", "settlement"),
        "/remittances",
        operators=FINANCE,
    ),
    Definition(
        "service.punctuality",
        "shipments",
        "抵港准点率|On-time arrivals",
        "实际抵港日不晚于原计划的票数 ÷ 同时有实际和原计划抵港日的票数。最新计划抵港准点率改用当前计划。|Jobs arriving by their initial ETA divided by those with both an actual arrival and initial ETA. The latest-plan measure uses the current ETA.",
        SERVICE_BASIS,
        ("准点率", "准时率", "按时到达率", "on-time arrival rate", "arrival punctuality"),
        "/shipments",
        source="运营分析 · 准点与停留|Operations · Service & dwell",
    ),
    Definition(
        "tasks.work",
        "tasks",
        "任务|Task",
        "有明确负责人、期限和完成说明的跟进事项。工作台还会汇集来自业务记录的提醒。|An assignment tracks ownership, deadlines and resolution. The worklist also includes reminders from business records.",
        "在任务中核对负责人、优先级、期限与完成依据。业务提醒要回到对应记录处理。|Check ownership, priority, due date and resolution in Tasks. Address reminders at their source.",
        ("跟进任务", "任务分派", "待办事项", "assignment"),
    ),
)

PROJECTED_BASIS = (
    "按单票业务日期选取有报价或费用的未取消业务。当前有效收入减成本，含预估，扣除已登记税额，不含代收代付。报价差额只比较有对应报价的业务。|"
    "Select live jobs by shipment dates. Projected results include estimates, less recorded tax, excluding pass-throughs. Compare only jobs with a matching quote."
)
PROFIT_RATIO = "合计业务毛利 ÷ 合计净收入，净收入为零时不计算。|Total gross profit over total net revenue, undefined at zero revenue."


def field(subject, name, meaning, aliases=(), *, roles=()):
    """Use the same field label, units and subject as the directory and its exports."""
    title = label(SUBJECTS[subject], name)
    unit = UNITS.get(name)
    if unit:
        title = "|".join(word + " (" + unit + ")" for word in title.split("|"))
    return Definition(
        subject + "." + name,
        subject,
        title,
        meaning,
        aliases=(*label(SUBJECTS[subject], name).split("|"), *aliases),
        roles=roles,
    )


FIELDS = (
    field(
        "consols",
        "eta",
        "预计抵达目的港或机场的日期。计划可能调整，实际到达要以到达凭据为准。|The expected arrival date at the destination port or airport. Verify the actual arrival against the recorded event.",
        ("eta", "预计抵达", "预计到港", "预计到达", "estimated arrival"),
    ),
    field(
        "consols",
        "etd",
        "预计从起运港或机场出发的日期。运输计划更新后，还可分别核对原计划和实际启运。|The expected departure date from the origin port or airport. Compare changes with the original plan and the actual departure.",
        ("etd", "预计离港", "预计启运", "estimated departure"),
    ),
    field(
        "shipments",
        "ready_on",
        "客户预计货物可交运的日期。询运价时用它核对运价有效期，另行核实实际发运日期。|When cargo is expected to be ready for handover. Check rate validity for that date and verify actual dispatch separately.",
        ("备货日期", "备货日", "cargo ready date"),
    ),
    field(
        "shipments",
        "weight",
        "货物连同包装的重量。按毛重计费时以此为基数，计费重量还要与体积重比较。|Weight including packaging. Gross-weight pricing uses this value. Chargeable weight also considers volumetric weight.",
    ),
    field(
        "shipments",
        "volume",
        "货物所占的总空间。按外包装尺寸换算立方米，每种尺寸按件数累加。|Total space occupied in cubic metres, summed over the external dimensions and count of each package size.",
    ),
    field(
        "customers",
        "terms_days",
        "与客户约定的付款期限天数。核对某份账单何时到期时，应查看该账单的到期日。|Agreed number of days for customer payment. Use the bill's own due date when checking a particular balance.",
        ("账期", "credit terms"),
    ),
    field(
        "quotes",
        "basis",
        "决定单价乘以什么数量。可按票、运输单元、毛重、体积、计费重量或计费吨计算。|Determines the quantity multiplied by a rate. Bases include jobs, units, gross weight, volume, chargeable weight and weight or measure.",
        ("计费方式", "运价单位", "rate basis"),
    ),
    Definition(
        "quotes.chargeable",
        "quotes",
        "计费重量|Chargeable weight",
        "取毛重和体积重的较大值，再按报价约定的进位单位向上取整。体积重（千克）= 体积（立方米）× 1,000,000 ÷ 该方案的体积系数。|Use the greater of gross and volumetric weight and round up to the quote increment. Volumetric kg = cubic metres × 1,000,000 ÷ the quote divisor.",
        "在报价中核对毛重、总体积、体积系数和进位单位。|Check gross weight, volume, divisor and increment in the quote.",
        ("计费重", "体积重", "volumetric weight"),
    ),
    Definition(
        "quotes.wm",
        "quotes",
        "计费吨|Weight or measure",
        "比较毛重（吨）和体积（立方米），取较大值后按报价的进位单位向上取整。|Use the higher of gross metric tonnes and cubic metres, rounded up to the quote increment.",
        aliases=("w/m", "w m"),
    ),
    Definition(
        "profit.projected",
        "shipments",
        "预计业务毛利|Projected gross profit",
        PROJECTED_BASIS,
        aliases=(
            "预计毛利",
            "预估毛利",
            "业务毛利",
            "毛利",
            "gross profit",
            "estimated profit",
            "projected profit",
        ),
        roles=COMMERCIAL,
        to="/analytics?report=profit",
        source="经营分析 · 业务毛利|Analytics · Job profitability",
    ),
    Definition(
        "profit.ratio",
        "shipments",
        "业务毛利率|Gross margin",
        PROFIT_RATIO,
        "预计口径含未开账的预估。要排除未开齐的单票，请看实际毛利率。|Projected results include estimates. Use actual gross margin to exclude jobs awaiting billing.",
        ("预计毛利率", "预估毛利率", "毛利率", "margin percentage"),
        roles=COMMERCIAL,
        to="/analytics?report=profit",
        source="经营分析 · 业务毛利|Analytics · Job profitability",
    ),
)


ALIASES = {
    "margin_pct": ("实际业务毛利率", "actual margin"),
    "actual_profit": ("实际毛利", "actual profit"),
    "destination_overrun_pct": ("目的港超支率", "目的地成本超支率"),
    "on_time": ("按时抵达",),
}


@lru_cache(maxsize=32)
def definitions(role):
    """Only visible indicators and rules can become evidence or suggested routes."""
    result = {
        entry.key: entry
        for entry in (*PHASES.values(), *ENQUIRIES, *WORKFLOWS, *FIELDS)
        if entry.visible(role)
    }
    for subject in allowed(role).values():
        for metric in available(subject, role).values():
            key = subject.key + "." + metric.name
            result[key] = Definition(
                key,
                subject.key,
                metric.title,
                metric.note,
                aliases=ALIASES.get(metric.name, ()),
                source=subject.proof,
                to="/shipments" if subject.key == "legs" else "",
            )
    return MappingProxyType(result)

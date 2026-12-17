# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Trusted workspace routes. UI components and board registrations own rendering and data."""

from dataclasses import dataclass, replace
from urllib.parse import urlencode

from ..foundation.roles import COMMERCIAL, DESK, FINANCE, LEADS, OPERATIONS, SALES, STAFF, Role
from ..semantics.catalogue import INTERNAL

AUDIT = (*LEADS, Role.AUDITOR)
ACCOUNTS = (*FINANCE, Role.AUDITOR)
TRANSFER = (*LEADS, Role.OPS, Role.SERVICE, Role.AUDITOR)
NOTICES = (*OPERATIONS, Role.DISPATCH)
READ_ONLY = tuple(r for r in INTERNAL if r not in COMMERCIAL)
STUDIO = (*STAFF, Role.AUDITOR)
GROUPS = ("main", "operations", "commercial", "team")


def pair(label):
    zh, _, en = label.partition("|")
    return (zh, en or zh)


@dataclass(frozen=True)
class View:
    # key is stable when a URL, label or translation changes. Only the server builds a URL.
    key: str
    title: str
    roles: tuple = INTERNAL
    route: str = ""
    kind: str = ""
    aliases: tuple = ()
    rail: str = ""
    ledger: str = ""
    section: str = ""
    renderer: str = ""
    pattern: str = ""
    query: tuple = ()
    category: str = "工作区|Workspace"
    context: str = ""
    requires: str = ""
    purpose: str = ""
    collection: str = ""
    count: str = ""

    @property
    def path(self):
        return self.route or "/" + self.key

    @property
    def url(self):
        return self.path + ("?" + urlencode(self.query) if self.query else "")

    @property
    def component(self):
        return self.renderer or self.key

    @property
    def template(self):
        return self.pattern or self.path

    @property
    def label(self):
        return (self.title, self.title) if self.key.startswith("saved.") else pair(self.title)

    def link(self):
        return dict(key=self.key, path=self.url, name=self.label)

    def place(self):
        terms = [*self.aliases]
        if self.ledger:
            terms.extend(pair(self.ledger))
        result = dict(**self.link(), kind=pair(self.category), terms=terms)
        if self.context:
            result["context"] = pair(self.context)
        return result

    def variant(self, key, title, *, route="", query=(), roles=None, aliases=(), purpose=""):
        return replace(
            self,
            key=key,
            title=title,
            roles=roles or self.roles,
            route=route or self.path,
            query=query,
            renderer=self.component,
            pattern=self.template,
            aliases=aliases,
            purpose=purpose,
            rail="",
            ledger="",
            section=self.section or self.key,
            count="",
        )


def collection(key, title, roles=INTERNAL, **kw):
    from ..semantics.catalogue import SUBJECTS

    return View(key, title, roles, kind=key if key in SUBJECTS else "", collection=key, **kw)


def account(key, title, roles=ACCOUNTS, **kw):
    return View(key, title, roles, ledger=title, section="charges", category="结算|Finance", **kw)


RFQ = View(
    "rfqs",
    "客户询价|Enquiries",
    DESK,
    rail="main",
    pattern="/rfqs/:id?",
    kind="inbox",
    purpose="跟进客户首次问价、补件、向供应商询价、比价、改报、成交和转单。|Follow client price requests from intake through supplier sourcing and quotes to conversion.",
    aliases=(
        "询价",
        "询盘",
        "客户询盘",
        "询价工作台",
        "RFQ",
        "RFQs",
        "customer enquiries",
        "customer inquiries",
        "customer enquiry",
        "customer inquiry",
        "inquiries",
    ),
)
RESPONSIBILITY = View(
    "responsibilities",
    "责任与时效|Work ownership",
    STAFF,
    rail="main",
    pattern="/responsibilities/:resource?/:id?",
    purpose="全部在办责任、当前经办人、分派与交接进度。|Open work, accountable people, dispatch and handover progress.",
    aliases=(
        "责任管理",
        "责任人",
        "负责人",
        "在办",
        "分派",
        "跟踪",
        "handover",
        "统一责任管理",
        "在办责任",
        "ownership",
        "dispatcher",
        "时效",
        "交接",
    ),
)
HANDOVER = View(
    "handover",
    "机构交接|Office transfers",
    TRANSFER,
    rail="operations",
    pattern="/handover/:section?/:id?",
    aliases=("跨机构交接", "office handover"),
)
SITES = View(
    "sites",
    "网点与货品|Sites and commodities",
    route="/directory/sites",
    pattern="/directory/:kind",
    renderer="directory",
    section="customers",
    aliases=("网点", "客户网点", "sites"),
)
RUNS = View(
    "bill-runs",
    "批量制单|Prepare receivables",
    FINANCE,
    pattern="/bill-runs/:id?",
    section="bills",
    category="结算|Finance",
    aliases=("批量开账", "合开", "draft batch", "batch billing runs"),
)
ANALYTICS = View(
    "analytics",
    "经营分析|Analytics",
    COMMERCIAL,
    rail="main",
    aliases=("运营分析", "运营报表", "reports", "operations analytics"),
)
PERFORMANCE = View(
    "performance",
    "运营分析|Operations analytics",
    READ_ONLY,
    rail="main",
    aliases=("运营报表", "reports", "performance"),
)
WORK = View(
    "work",
    "业务目录|Workspaces",
    rail="operations",
    pattern="/work/:slug?/:id?",
    aliases=("作业目录", "业务模块", "workflows"),
)
AIR_CENTER = "work.air-files"
BOARD_ALIASES = {
    "air-files": ("空运中心", "Air freight", "航空运单", "MAWB", "HAWB", "air waybills"),
    "air-bookings": ("空运订舱", "航空订舱", "空运交接", "航司订舱", "air bookings", "air booking"),
    "ocean-bookings": ("海运订舱", "船公司订舱", "FCL", "LCL", "ocean bookings", "ocean booking"),
}
# Raw record identifiers never appear in the public catalogue. Required records
# must come from an authorised selection or be opened via the source workflow.
PAGES = (
    View("home", "运营总览|Overview", route="/", rail="main", aliases=("首页", "工作台", "home")),
    View(
        "studio",
        "智能作业台|AI workbench",
        STUDIO,
        rail="main",
        aliases=(
            "作业台",
            "AI",
            "智能",
            "助手",
            "方案",
            "复盘",
            "决策",
            "建议",
            "assistant",
            "decisions",
            "proposals",
            "studio",
        ),
    ),
    RFQ,
    collection(
        "inbox",
        "委托收件箱|Inbox",
        rail="main",
        count="mail",
        purpose="原始邮件、委托内容、附件、识别结果和人工核对。|Original messages, instructions, attachments, extraction and manual review.",
        aliases=("委托", "委托箱", "收单", "邮件", "转委托", "mail", "booking", "intake"),
    ),
    View(
        "decisions",
        "待处理|Action center",
        rail="main",
        count="urgent",
        aliases=("决策", "decisions"),
    ),
    RESPONSIBILITY,
    View(
        "explore",
        "业务视图|Business views",
        rail="main",
        kind="shipments",
        aliases=("业务分析视图", "动态业务视图", "explore"),
        purpose="查询业务数据、添加列和条件、分组统计、保存个人与团队视图。|Explore authorised fields, conditions, groups, personal and team views.",
    ),
    View(
        "bills",
        "业务账单|Bills",
        COMMERCIAL,
        rail="main",
        kind="bills",
        ledger="账单管理|Freight bills",
        pattern="/bills/:id?/:mode?",
        aliases=(
            "应收账单",
            "应付账单",
            "票据",
            "核销",
            "账单",
            "开账",
            "账单复核",
            "结算",
            "发票",
            "AR",
            "AP",
            "invoices",
            "billing",
            "accounts payable",
            "accounts receivable",
        ),
    ),
    ANALYTICS,
    PERFORMANCE,
    WORK,
    collection(
        "shipments",
        "单票业务|Shipments",
        rail="operations",
        aliases=("票", "单票", "业务", "jobs", "shipment"),
    ),
    collection(
        "consols",
        "集运管理|Consolidations",
        rail="operations",
        aliases=("集运", "集拼", "拼箱", "拼单", "consolidation"),
    ),
    View(
        "carrier-notices",
        "承运通知|Carrier notices",
        NOTICES,
        rail="operations",
        pattern="/carrier-notices/:id?",
    ),
    HANDOVER,
    collection("containers", "集装箱|Containers", rail="operations", aliases=("货柜", "container")),
    collection(
        "documents",
        "单证中心|Documents",
        rail="operations",
        aliases=("单证", "附件", "文件", "提单", "files", "document"),
    ),
    View("map", "航线地图|Route map", rail="operations", aliases=("地图", "map")),
    collection("customers", "客户管理|Customers", rail="commercial", aliases=("客户", "customer")),
    View(
        "pipeline",
        "销售机会|Opportunities",
        COMMERCIAL,
        rail="commercial",
        pattern="/pipeline/:id?",
    ),
    collection("rates", "运价中心|Rates", COMMERCIAL, rail="commercial", aliases=("运价", "rate")),
    collection(
        "quotes", "报价管理|Quotes", COMMERCIAL, rail="commercial", aliases=("报价", "quote")
    ),
    collection(
        "charges",
        "费用结算|Charges",
        COMMERCIAL,
        rail="commercial",
        ledger="费用明细|Charges",
        aliases=("费用", "录费用", "charge lines", "charge"),
    ),
    collection("tasks", "任务中心|Tasks", rail="team", aliases=("任务", "task")),
    collection("rules", "流程规则|Workflows", rail="team", aliases=("规则", "自动化规则")),
    collection("audit", "审计日志|Audit log", AUDIT, rail="team", aliases=("审计", "audit")),
    View(
        "quality",
        "AI 质量评估|AI quality",
        AUDIT,
        aliases=("AI质量", "模型质量", "AI quality review"),
        section="audit",
    ),
    View(
        "settings",
        "空间设置|Settings",
        aliases=(
            "设置",
            "账号",
            "机构",
            "岗位",
            "权限",
            "语言",
            "组织",
            "邀请",
            "team",
            "language",
            "members",
            "office",
        ),
    ),
    View(
        "retention",
        "归档与保留|Retention",
        (Role.ADMIN, Role.AUDITOR),
        route="/settings/retention",
        section="settings",
        aliases=("证据保留", "档案保留", "保留策略"),
    ),
    SITES,
    SITES.variant(
        "products",
        "货品|Commodities",
        route="/directory/products",
        aliases=("货品档案", "商品", "products"),
    ),
    View("duties", "岗位交接|Staff handover", LEADS, pattern="/duties/:id?", section="tasks"),
    View("teamwork", "团队分派|Team assignments", LEADS, section="tasks"),
    View("capacity", "智能承运分配|Plan carrier capacity", SALES, section="work"),
    View(
        "opening-shipments",
        "在办交接|Cutover",
        (*OPERATIONS, Role.AUDITOR),
        pattern="/opening-shipments/:id?",
        section="shipments",
        aliases=("在办单票", "opening shipments"),
    ),
    HANDOVER.variant("handover.in", "接收交接|Incoming transfers", route="/handover/in"),
    HANDOVER.variant("handover.out", "发出交接|Outgoing transfers", route="/handover/out"),
    RESPONSIBILITY.variant("ownership.mine", "我负责|My work", query=(("scope", "mine"),)),
    RESPONSIBILITY.variant(
        "ownership.incoming", "待我接手|Awaiting my acceptance", query=(("scope", "incoming"),)
    ),
    RESPONSIBILITY.variant(
        "ownership.dispatch", "待分派|Awaiting dispatch", query=(("scope", "dispatch"),)
    ),
    RESPONSIBILITY.variant("ownership.review", "待复核|Review", query=(("scope", "review"),)),
    RESPONSIBILITY.variant("ownership.waiting", "等待中|Waiting", query=(("scope", "waiting"),)),
    RESPONSIBILITY.variant("ownership.late", "已超时|Overdue work", query=(("scope", "late"),)),
    RESPONSIBILITY.variant(
        "ownership.analysis",
        "停留分析|Dwell analysis",
        roles=LEADS,
        query=(("tab", "analysis"),),
        purpose="按负责人、业务和阶段追踪节点停留与超时，分析转派、接手和等待时间，定位流程瓶颈。|Find bottlenecks by stage, work type and owner. Compare dwell, delays, dispatch, handover and waiting times.",
        aliases=(
            "卡点",
            "瓶颈",
            "运营卡点",
            "超时",
            "任务流转",
            "停留与超时",
            "bottlenecks",
            "dwell time",
        ),
    ),
    RESPONSIBILITY.variant(
        "ownership.roster",
        "值班安排|Duty roster",
        roles=LEADS,
        query=(("tab", "roster"),),
        aliases=("值班", "分派值班"),
    ),
    RUNS,
    RUNS.variant(
        "bill-runs.history", "制单批次|Billing runs", query=(("view", "history"),), roles=COMMERCIAL
    ),
    account("payables", "供应商对账|Supplier matching", pattern="/payables/:id?"),
    account("accruals", "成本预提|Accruals", COMMERCIAL),
    account("funds", "资金申请|Funding", pattern="/funds/:id?"),
    account(
        "aging",
        "账龄与对账|Open accounts",
        COMMERCIAL,
        aliases=(
            "未清",
            "应收",
            "应付",
            "逾期",
            "账龄",
            "账期",
            "aging",
            "ageing",
            "overdue",
            "balances",
        ),
    ),
    account("statements", "期间对账|Statements", COMMERCIAL, pattern="/statements/:id?"),
    account("periods", "业务账与锁账|Freight register", pattern="/periods/:id?"),
    account("credit", "客户授信|Credit", COMMERCIAL, pattern="/credit/:id?"),
    account("receipts", "到账核实|Receipt matching", pattern="/receipts/:id?"),
    account(
        "collections",
        "回款跟进|Collections",
        aliases=("催款", "催收", "收款", "chase", "collection"),
    ),
    account("cashflow", "收付预测|Cash outlook"),
    account(
        "remittances",
        "收付流水|Remittances",
        COMMERCIAL,
        kind="remittances",
        aliases=(
            "收款",
            "付款",
            "核销",
            "结清",
            "核销流水",
            "资金流水",
            "收付款",
            "payments",
            "refunds",
            "receipts",
            "remittance",
        ),
    ),
    account("opening-balances", "期初往来|Opening balances", pattern="/opening-balances/:id?"),
    View(
        "summary",
        "经营概览|Analytics summary",
        COMMERCIAL,
        route="/analytics/summary",
        section="analytics",
    ),
    View(
        "branches",
        "机构对比|Branch comparison",
        AUDIT,
        route="/analytics/branches",
        section="analytics",
        aliases=("分支对比", "跨机构对比"),
    ),
    View(
        "office",
        "机构报表|Office report",
        AUDIT,
        route="/analytics/office/:id",
        section="analytics",
        requires="office",
    ),
    View(
        "brief",
        "作业方案详情|Work plan details",
        STUDIO,
        route="/studio/:id",
        requires="briefs",
        section="studio",
    ),
    View(
        "client-access",
        "客户门户授权|Client access",
        LEADS,
        route="/client-access/:id",
        requires="customers",
        section="customers",
    ),
    View(
        "air-charges",
        "运单费用核对|Waybill charges",
        COMMERCIAL,
        route="/air-charges/:id/:scope?/:record?",
        requires="air-files",
        section=AIR_CENTER,
    ),
    View(
        "booking-review",
        "海运订舱历史与跟进|Booking review",
        COMMERCIAL,
        route="/booking-review/:id",
        requires="ocean-bookings",
        section="analytics",
    ),
    View(
        "flight-recovery",
        "航班恢复|Flight recovery",
        NOTICES,
        route="/flight-recovery/:id/:record?",
        requires="flights",
        section=AIR_CENTER,
    ),
)
LEDGER = (
    "charges",
    "bills",
    "payables",
    "accruals",
    "funds",
    "aging",
    "statements",
    "periods",
    "credit",
    "receipts",
    "collections",
    "cashflow",
    "remittances",
    "opening-balances",
)

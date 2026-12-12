# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db.models import F
from django.utils import timezone

from ..access import FINANCE, LEADS, revise
from ..boards.base import (
    Board,
    command,
    group,
    label,
    link,
    note,
    option,
    page,
    register,
    stamp,
    state,
    suggestions,
    table,
)
from ..boards.forms import Lookup, choice, code, day, flag, instant, lines, number, proof, ref, text
from ..boards.freight import amount_text as num
from ..boards.freight import currency, money, qty
from ..controls.registers import REVIEW, independent
from ..models import Role
from ..money import formatted
from ..warehouse import common as c
from . import returns as s
from . import service as f
from .models import CartonLine, RefundReview, ReturnGrade, ReturnIntake, ReturnItem, ReturnRequest

REQUEST = (*c.STORE, Role.OPS, Role.SERVICE)
FIN_READ = (*FINANCE, Role.AUDITOR)
SHIP_COLUMNS = ["箱号|Carton", "SKU", "批号或序列号|Batch or serial", "实发|Sent", "可退|Available"]
LINE = Lookup(
    CartonLine,
    (
        "carton__number",
        "position__lot__product__sku",
        "position__lot__serial",
        "position__lot__batch",
    ),
    lambda x: (
        f"{x.carton.number} · {x.position.lot.product.sku} · {x.position.lot.serial or x.position.lot.batch} · {num(s.balance(x))}"
    ),
    lambda q, req, r: q.filter(carton__order=r, carton__state="sent").select_related(
        "position__lot__product", "carton"
    ),
)


def request_fields(order=None):
    return [
        ref(
            "contract",
            "退回仓协议|Returns agreement",
            c.CONTRACTS,
            default=order.contract_id if order else None,
        ),
        code("reference", "售后编号|Request reference", 100),
        choice("remedy", "补偿方式|Remedy", s.REMEDIES),
        choice("cause", "原因|Reason", s.CAUSES),
        day("due", "要求退回日|Return by"),
        text("carrier", "退运承运人|Carrier", 120, False),
        text("tracking", "退运跟踪号|Tracking", 120, False),
        lines(
            "items",
            "退回明细|Return items",
            [ref("line", "原箱内货物|Carton contents", LINE), qty()],
        ),
        proof("退货请求和依据|Request and basis"),
    ]


def history(r):
    if r.state not in ("sent", "delivered"):
        return None
    return table(
        "退货跟进|Returns",
        ["退货单|RMA", "退回日|Due", "补偿|Remedy", "状态|State"],
        [
            [link(x, s.SLUG), x.due, label(s.REMEDIES[x.remedy]), state(x.state, s.STATES)]
            for x in r.returns.order_by("-id")[:100]
        ],
    )


def site(r):
    return r.contract.warehouse


ITEM = Lookup(
    ReturnItem,
    ("line__carton__number", "line__position__lot__product__sku", "line__position__lot__serial"),
    lambda x: (
        f"{x.line.carton.number} · {x.line.position.lot.product.sku} · {num(x.quantity - x.received)}"
    ),
    lambda q, req, r: q.filter(request=r, quantity__gt=F("received")).select_related(
        "line__carton", "line__position__lot__product"
    ),
)
RECEIPT = Lookup(
    ReturnIntake,
    ("number", "reference", "position__lot__product__sku", "position__lot__serial"),
    lambda x: (
        f"{x.number} · {x.position.lot.product.sku} · {x.position.bin.code} · {num(x.quantity - x.graded)}"
    ),
    lambda q, req, r: q.filter(item__request=r, quantity__gt=F("graded")).select_related(
        "position__bin", "position__lot__product"
    ),
)
GRADE = Lookup(
    ReturnGrade,
    ("number", "position__lot__product__sku", "position__lot__serial"),
    lambda x: f"{x.number} · {x.grade} · {x.position.lot.product.sku} · {num(x.quantity)}",
    lambda q, req, r: q.filter(receipt__item__request=r, resolution="").select_related(
        "position__lot__product"
    ),
)
AT = instant("at", "实际时间|Time")
TARGET = code("target", "目标位实扫|Scan target", 60, scanner=True)
SCAN = text("scan", "商品、序列号或库存实扫|Item, serial or stock scan", 250, scanner=True)
RECEIVED = ref("receipt", "收货批次|Intake", RECEIPT)


def open_items(r):
    return r.state == "intake"


def pending(r):
    return r.state == "refund" and not r.refunds.exclude(state__in=("void", "declined")).exists()


def authority(r):
    return group(
        "授权和交接|Authority",
        [
            ("出货单|Outbound", link(r.order, f.OUT)),
            ("货主|Owner", c.owner(r.contract)),
            ("收货方|Recipient", r.order.recipient),
            ("售后编号|Return reference", r.reference),
            ("退回仓|Site", c.at_site(r.contract.warehouse)),
            ("应退回|Return by", r.due),
            ("补偿方式|Remedy", label(s.REMEDIES[r.remedy])),
            ("退货原因|Cause", label(s.CAUSES[r.cause])),
            ("退运承运人|Carrier", r.carrier),
            ("退运跟踪号|Tracking", r.tracking),
            ("申请人|Applicant", r.author.user.username),
            ("请求|Request", r.evidence),
            ("审批人|Reviewer", r.reviewer.user.username if r.reviewer else ""),
            ("审批依据|Decision", r.decision),
            ("核实人|Closure by", r.finalizer.user.username if r.finalizer else ""),
            ("收货核实时间|Reconciled", stamp(r.finalized)),
            ("差异|Variance", r.finding),
            ("结果|Outcome", r.reason),
        ],
    )


def consignment(items):
    return table(
        "退回授权|Authorized goods",
        [*SHIP_COLUMNS[:3], "授权|Requested", "实收|Received"],
        [
            [
                link(x.line.carton, "cartons"),
                x.line.position.lot.product.sku,
                c.lot_label(x.line.position.lot),
                num(x.quantity),
                num(x.received),
            ]
            for x in items
        ],
    )


def trail(receipts):
    return table(
        "点收明细|Intakes",
        [
            "收货|Receipt",
            "交接号|Reference",
            "库存|Stock",
            "批次|Lot",
            "实收|Received",
            "待检|Pending",
            "异常|Flags",
            "温度 °C|Temp °C",
            "说明|Note",
            "经办|Handler",
            "时间|At",
            "凭据|Evidence",
        ],
        [
            [
                x.number,
                x.reference,
                c.stock(x.position),
                c.lot_label(x.position.lot),
                num(x.quantity),
                num(x.quantity - x.graded),
                label(
                    "|".join(" · ".join(s.FLAGS[v].split("|")[i] for v in x.flags) for i in (0, 1))
                )
                if x.flags
                else "",
                num(x.temperature),
                x.note,
                x.event.actor.user.username,
                stamp(x.event.at),
                link(x.event, c.EVENTS),
            ]
            for x in receipts
        ],
    )


def grading(rows):
    return table(
        "检验与处置|Inspection and disposition",
        [
            "分级单|Check",
            "收货|Receipt",
            "数量|Units",
            "历史建议|Suggested",
            "判定|Grade",
            "补偿|Eligible",
            "去向|Destination",
            "处置|Outcome",
            "依据|Basis",
            "处置单号|Disposition",
            "实绩|Event",
        ],
        [
            [
                x.number,
                x.receipt.number,
                num(x.quantity),
                label(s.GRADES[x.suggestion["grade"]]),
                label(s.GRADES[x.grade]),
                label("是|Yes" if x.eligible else "否|No"),
                c.stock(x.target or x.position),
                label(s.RESOLUTION[x.resolution]) if x.resolution else "",
                x.event.evidence,
                x.trace,
                link(x.final or x.event, c.EVENTS),
            ]
            for x in rows
        ],
    )


@register
class Returns(c.StockBoard):
    slug = s.SLUG
    model = ReturnRequest
    title = "退换货|Returns"
    subtitle = "在原出货指令发起申请，按实收分级与处置。|Start on a dispatched order, then inspect returned items."
    noun = "退货单|Return"
    read = (*c.INSPECT, Role.FINANCE, Role.ACCOUNTANT)
    states = s.STATES
    select = (
        "contract__warehouse",
        "contract__owner",
        "order",
        "author__user",
        "reviewer__user",
        "finalizer__user",
    )
    search = (
        "number",
        "reference",
        "order__number",
        "tracking",
        "contract__owner__name",
        "items__line__carton__number",
        "items__line__position__lot__product__sku",
    )
    filters = {
        "customer": "contract__owner_id",
        "shipment": "order__shipment_id",
        "order": "order_id",
    }
    columns = [
        "退货单|RMA",
        "原单|Original",
        "货主|Owner",
        "退回仓|Site",
        "原因|Reason",
        "补偿|Remedy",
        "应退回|Due",
        "进度|Status",
    ]

    def row(self, r):
        return [
            link(r, self.slug, hint=r.reference),
            r.order.number,
            r.contract.owner.name,
            r.contract.warehouse.code,
            label(s.CAUSES[r.cause]),
            label(s.REMEDIES[r.remedy]),
            r.due,
            state(r.state, self.states),
        ]

    def display(self, r):
        rows = list(s.items(r))
        received = list(s.receipts(r))
        grades = list(s.grades(r))
        allowed = self.req.member.role in FIN_READ
        output = None
        if r.remedy == "exchange":
            output = table(
                "补发进度|Replacements",
                ["出货单|Order", "来源|Reference", "进度|State"],
                [
                    [link(x, f.OUT), x.reference, state(x.state, f.STATUS)]
                    for x in r.replacements.order_by("pk")
                ],
            )
        if r.remedy == "refund" and allowed:
            output = table(
                "退款跟进|Refund review",
                ["核对单|Review", "来源|Original", "币种|Currency", "金额|Amount", "进度|Status"],
                [
                    [
                        link(x, s.REFUNDS),
                        x.original,
                        x.currency,
                        formatted(x.amount, x.currency),
                        state(x.state, Refunds.states),
                    ]
                    for x in r.refunds.order_by("pk")
                ],
            )
        summary = authority(r)
        cargo = consignment(rows)
        return page(
            summary,
            cargo,
            trail(received),
            grading(grades),
            table(
                "核准补偿范围|Eligible items",
                ["SKU", "数量|Units", "单位|Unit"],
                [[p.sku, num(n), p.uom] for p, n in s.eligible(r).items()],
            )
            if r.remedy != "inspect"
            else None,
            group(
                "退款申请限额|Refund ceiling",
                [
                    (
                        "原销售单商品金额上限|Eligible sale value",
                        r.order.sale.currency
                        + " "
                        + formatted(s.sale_ceiling(r), r.order.sale.currency),
                    )
                ],
            )
            if allowed and r.remedy == "refund" and r.order.sale_id and r.finalized
            else None,
            output,
            prints=[
                dict(
                    title=["退货授权", "Return authorization"],
                    code=r.number,
                    sections=[summary, cargo],
                    footer=["请随货附原箱识别信息", "Return with original carton references"],
                )
            ]
            if r.state in ("approved", "intake")
            else [],
            extra=dict(
                state=r.state,
                items=[
                    dict(id=x.pk, quantity=num(x.quantity), received=num(x.received)) for x in rows
                ],
                receipts=[
                    dict(
                        id=x.pk,
                        lot=x.position.lot_id,
                        quantity=num(x.quantity),
                        pending=num(x.quantity - x.graded),
                        flags=x.flags,
                    )
                    for x in received
                ],
                grades=[
                    dict(id=x.pk, grade=x.grade, eligible=x.eligible, resolution=x.resolution)
                    for x in grades
                ],
            ),
        )

    @command(
        "review",
        "核准退货|Authorize",
        [choice("decision", "决定|Decision", REVIEW), proof()],
        roles=LEADS,
        when=lambda r: r.state == "draft",
        style="primary",
    )
    def review(self, r, d):
        s.decision(self, r, d)

    @command(
        "cancel",
        "撤销|Cancel",
        [proof()],
        roles=LEADS,
        when=lambda r: r.state in ("draft", "approved"),
    )
    def cancel(self, r, d):
        revise(r, state="void", reason=d["evidence"])
        s.tasks(self, r)

    @command(
        "receive",
        "点收退货|Receive return",
        [
            ref("item", "退回明细|Item", ITEM),
            code("carton", "实扫原箱号|Original carton", 48),
            SCAN,
            qty(),
            ref("bin", "退货位|Returns bin", c.bins("returns", warehouse=site)),
            TARGET,
            c.PLATE,
            AT,
            code("reference", "收货交接号|Intake reference", 100),
            number("temperature", "实测温度 °C|Temperature °C", -150, 150, 2, required=False),
            flag("damaged", "有残损|Damage"),
            text("note", "异常说明|Exception notes", 300, False),
            proof(),
        ],
        when=lambda r: (
            r.state in ("approved", "intake")
            and r.items.filter(quantity__gt=F("received")).exists()
        ),
        style="primary",
    )
    def receive(self, r, d):
        s.intake(self, r, d)

    @command(
        "assess", "建议分级|Suggest grade", [RECEIVED], when=open_items, preview=True, style="ai"
    )
    def assess(self, r, d):
        x = d["receipt"]
        advice = s.assessment(x, timezone.now())
        count = advice["eligible"]
        g = advice["grade"]
        detail = f"同仓同货主最近 150 条同商品检验中，{count} 条原因与异常相同。|{count} matching cases among the last 150 checks for this product and agreement."
        notes = (
            []
            if advice["restock"]
            else [
                note(
                    "售卖受限，请先核实异常。|Restocking is restricted. Resolve exceptions first.",
                    "warning",
                )
            ]
        )
        return suggestions(
            "grade",
            [
                option(
                    s.GRADES[g],
                    detail,
                    dict(receipt=x.pk, quantity=num(x.quantity - x.graded), grade=g),
                )
            ],
            "按历史频次和隔离优先先验排序。须检查实物。|Ranked using past decisions with a prior for quarantine. Inspect the goods.",
            notes=notes,
        )

    @command(
        "grade",
        "检验分级|Inspect",
        [
            RECEIVED,
            SCAN,
            qty(),
            choice("grade", "质量处置|Grade", s.GRADES),
            flag("eligible", "该数量同意补偿|Eligible for remedy", False),
            ref(
                "bin",
                "处置位|Destination",
                c.bins("reserve", "pick", "value", "hold", warehouse=site),
            ),
            TARGET,
            c.PLATE,
            AT,
            proof("分级与补偿依据|Quality and remedy rationale"),
        ],
        when=open_items,
    )
    def grade(self, r, d):
        s.grade(self, r, d)

    @command(
        "dispose",
        "处置核验|Confirm disposition",
        [
            ref("grade", "分级单|Check", GRADE),
            code("source", "来源位实扫|Scan origin", 60, scanner=True),
            SCAN,
            qty(),
            choice("resolution", "处置方式|Resolution", s.RESOLUTION),
            code("reference", "返修、复验、退供或报废单号|Disposition reference", 100),
            ref(
                "bin",
                "恢复可售上架位|Restock bin",
                c.bins("reserve", "pick", warehouse=site),
                False,
            ),
            code("target", "上架实扫|Restock location", 60, False, scanner=True),
            c.PLATE,
            AT,
            proof(),
        ],
        when=lambda r: open_items(r) and s.grades(r).filter(resolution="").exists(),
        roles=LEADS,
    )
    def dispose(self, r, d):
        s.dispose(self, r, d)

    @command(
        "finalize",
        "结束收货|Reconcile returns",
        [text("finding", "短收与差异结论|Short receipt investigation", 300, False), proof()],
        when=open_items,
        roles=LEADS,
    )
    def finalize(self, r, d):
        s.finalize(self, r, d)

    @command(
        "replace",
        "安排补发|Create replacement",
        [
            ref("contract", "补发协议|Agreement", c.CONTRACTS),
            text("reference", "补发编号|Reference", 120),
            text("carrier", "承运人|Carrier", 120),
            text("service", "服务|Service", 120),
            instant("due", "交期|Delivery by"),
            proof(),
        ],
        when=lambda r: r.state == "exchange",
        roles=REQUEST,
        style="primary",
    )
    def replace(self, r, d):
        return s.replace(self, r, d)

    @command(
        "refund",
        "登记退款申请|Prepare refund",
        [
            text("original", "原账单或支付记录|Original invoice or payment", 100),
            currency(),
            money("amount", "拟退金额|Refund amount"),
            proof("获准项目、金额和原始凭据核实|Check eligible goods, amount and original payment"),
        ],
        when=pending,
        roles=FINANCE,
        style="primary",
    )
    def refund(self, r, d):
        return s.refund(self, r, d)


@register
class Refunds(Board):
    module = "finance"
    slug = s.REFUNDS
    title = "退货退款核对|Refund reconciliation"
    subtitle = "从退货单发起，在此独立核准并核对外部回执。|Start on a return. Approve and match external receipts here."
    noun = "退款核对|Refund"
    read = FIN_READ
    write = FINANCE
    states = {
        "draft": "待审批|Pending",
        "approved": "待核对|Match receipt",
        "declined": "已退回|Declined",
        "done": "已核对|Matched",
        "void": "已撤销|Cancelled",
    }
    model = RefundReview
    search = (
        "number",
        "original",
        "request__number",
        "request__reference",
        "reference",
        "request__contract__owner__name",
    )
    select = ("request__contract__owner", "author__user", "reviewer__user", "operator__user")
    columns = [
        "退款核对|Refund",
        "退货单|RMA",
        "货主|Owner",
        "原账单|Original",
        "币种|Currency",
        "金额|Amount",
        "状态|State",
    ]

    def row(self, r):
        return [
            link(r, self.slug),
            link(r.request, s.SLUG),
            r.request.contract.owner.name,
            r.original,
            r.currency,
            formatted(r.amount, r.currency),
            state(r.state, self.states),
        ]

    def display(self, r):
        return page(
            group(
                "核对依据|Review",
                [
                    ("退货单|Return", link(r.request, s.SLUG)),
                    ("原账单|Original", r.original),
                    ("货主|Owner", c.owner(r.request.contract)),
                    ("申请人|Applicant", r.author.user.username),
                    ("申请依据|Request", r.evidence),
                    ("审批人|Reviewer", r.reviewer.user.username if r.reviewer else ""),
                    ("决定|Decision", r.decision),
                    ("回执编号|External receipt", r.reference),
                    ("实际时间|Receipt time", stamp(r.reconciled)),
                    ("核对人|Matched by", r.operator.user.username if r.operator else ""),
                    ("核对依据|Receipt evidence", r.receipt),
                    ("撤销|Cancellation", r.reason),
                ],
            ),
            table(
                "可退项目|Eligible items",
                ["SKU", "数量|Quantity", "单位|Units"],
                [[p["sku"], p["quantity"], p["uom"]] for p in r.basis.values()],
            ),
            metrics=[
                ("币种|Currency", r.currency),
                ("核对金额|Amount", formatted(r.amount, r.currency)),
            ],
            extra=dict(state=r.state, basis=r.basis, amount=formatted(r.amount, r.currency)),
            notes=[
                note(
                    "只核对外部退款记录，系统不发起付款。|Matches external refunds. No payment will be sent."
                )
            ],
        )

    @command(
        "review",
        "独立审批|Approve refund",
        [choice("decision", "决定|Decision", REVIEW), proof()],
        when=lambda r: r.state == "draft",
        roles=LEADS,
        style="primary",
    )
    def decision(self, r, d):
        independent(self, r)
        revise(
            r,
            state="approved" if d["decision"] == "accept" else "declined",
            reviewer=self.req.member,
            decision=d["evidence"],
        )
        revise(r.request)

    @command(
        "cancel",
        "撤销未付申请|Cancel unpaid review",
        [proof()],
        when=lambda r: r.state in ("draft", "approved"),
        roles=LEADS,
    )
    def cancel(self, r, d):
        independent(self, r)
        revise(r, state="void", reason=d["evidence"])
        revise(r.request)

    @command(
        "match",
        "核对外部退款|Match receipt",
        [
            currency(),
            money("amount", "实退金额|Amount paid"),
            code("reference", "退款回执号|Receipt ID", 100),
            AT,
            proof(),
        ],
        when=lambda r: r.state == "approved",
        style="primary",
    )
    def confirm(self, r, d):
        s.confirm(self, r, d)

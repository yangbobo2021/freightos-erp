# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import LEADS
from ..boards.base import command, group, label, link, page, register, stamp, state, table
from ..boards.forms import (
    Lookup,
    area,
    choice,
    code,
    count,
    day,
    flag,
    instant,
    lines,
    proof,
    ref,
    text,
)
from ..boards.freight import amount_text as num
from ..boards.freight import qty
from ..controls.registers import CODES, REVIEW
from ..supply.catalog import PRODUCTS
from . import common as c
from . import kit_plan as plan
from . import kitting
from .models import KitInput, KitOrder, KitOutput, MaterialBill


@register
class Bills(c.StockBoard):
    slug = plan.BILLS
    title = "物料清单|Bills of materials"
    noun = "物料清单|Bill of materials"
    subtitle = "核准每批投入、产出和拆解权限。|Approve material usage, yield and reversal rights."
    model = MaterialBill
    states = CODES
    search = (
        "number",
        "product__owner__name",
        "product__sku",
        "code",
        "edition",
        "parts__product__sku",
    )
    select = ("product__owner", "author__user", "reviewer__user")
    columns = [
        "清单|Bill",
        "货主|Owner",
        "商品|Product",
        "修订|Revision",
        "工序|Process",
        "状态|Status",
    ]

    def row(self, r):
        return [
            link(r, self.slug),
            r.product.owner.name,
            c.product(r.product),
            f"{r.code} · {r.edition}",
            label(plan.KINDS[r.kind]),
            state(r.state, self.states),
        ]

    def display(self, r):
        return page(
            group(
                "加工标准|Specification",
                [
                    ("货主|Owner", r.product.owner.name),
                    ("版本|Revision", r.code + " · " + r.edition),
                    ("产物|Output", c.product(r.product)),
                    ("每批产出|Yield per run", num(r.quantity) + " " + r.product.uom),
                    ("允许拆解|Reversible", label("是|Yes" if r.reversible else "否|No")),
                    ("作业说明|Instructions", r.instructions),
                    ("编制|Created by", r.author.user.username),
                    ("依据|Evidence", r.evidence),
                    ("审批|Reviewed by", r.reviewer.user.username if r.reviewer_id else ""),
                    ("审批依据|Decision", r.decision),
                    ("变更|Change", r.reason),
                ],
            ),
            table(
                "物料投入|Materials",
                ["SKU", "商品|Name", "每批用量|Per run", "单位|Unit"],
                [
                    [c.product(x.product), x.product.name, num(x.quantity), x.product.uom]
                    for x in plan.components(r)
                ],
            ),
            table(
                "近期工单|Recent work orders",
                ["工单|Order", "批数|Runs", "工序|Process", "状态|Status"],
                [
                    [
                        link(o, plan.SLUG),
                        o.runs,
                        label(plan.OPS[o.operation]),
                        state(o.state, Orders.states),
                    ]
                    for o in r.orders.order_by("-pk")[:30]
                ],
            ),
            extra=dict(state=r.state),
        )

    @command(
        "new",
        "编制物料清单|Create revision",
        [
            ref("product", "产物|Output product", PRODUCTS),
            code("code", "清单代码|Code", 64),
            code("edition", "版本|Revision", 32),
            choice("kind", "工序|Process", plan.KINDS),
            qty("quantity", "每批产出|Yield per run"),
            flag("reversible", "允许按清单拆解|Allow disassembly"),
            lines(
                "parts",
                "投入物料|Materials",
                [ref("product", "商品|Product", PRODUCTS), qty("quantity", "每批用量|Per run")],
            ),
            area("instructions", "作业说明|Instructions", 1000, True),
            proof(),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        return plan.submit(self, d)

    @command(
        "review",
        "复核清单|Review specification",
        [choice("decision", "审批决定|Decision", REVIEW), proof()],
        roles=LEADS,
        when=lambda r: r.state == "draft",
        style="primary",
    )
    def review(self, r, d):
        plan.review(self, r, d)

    @command(
        "withdraw", "停用|Withdraw", [proof()], roles=LEADS, when=lambda r: r.state == "active"
    )
    def withdraw(self, r, d):
        plan.retire(self, r, "withdrawn", d["evidence"])


RECIPE = Lookup(
    MaterialBill,
    ("number", "code", "edition", "product__sku", "product__owner__name"),
    lambda x: f"{x.code} · {x.edition} · {x.product.sku} · {x.product.owner.name}",
    lambda q, req, r: q.filter(state="active").select_related("product__owner"),
)

SCOPE = [
    ref("contract", "仓储协议|Agreement", c.CONTRACTS),
    ref("recipe", "物料清单|Material revision", RECIPE),
    choice("operation", "作业|Operation", plan.OPS),
    ref("station", "加工位|Station", c.bins("value")),
    day("due", "要求完成日|Due"),
    count("runs", "加工批数|Runs", 1, 1000000),
]
AT = instant("at", "实际时间|Time")
STATION = code("station", "实扫加工位|Station scan", 60)
SCAN = text("scan", "库存号、商品条码或序列号|Stock, barcode or serial", 250, scanner=True)


def item_lookup(model):
    return Lookup(
        model,
        (
            "position__number",
            "position__lot__product__sku",
            "position__lot__serial",
            "position__lot__batch",
        ),
        lambda x: (
            f"{x.position.lot.product.sku} · {x.position.number} · {x.position.lot.serial or x.position.lot.batch} · {num(x.quantity)}"
        ),
        lambda q, req, r: q.filter(order=r).select_related("position__lot__product"),
    )


MATERIAL = item_lookup(KitInput)
RESULT = item_lookup(KitOutput)
TARGET = c.bins("reserve", "pick", "hold", warehouse=lambda r: r.contract.warehouse)
OUTCOMES = {"free": "合格|Accept", "hold": "隔离|Hold"}


@register
class Orders(c.StockBoard):
    slug = plan.SLUG
    title = "加工与拆组|Work orders"
    subtitle = "按库存和工位排单，扫码领用并检验产出。|Check availability, issue materials and verify yield."
    noun = "加工工单|Work order"
    model = KitOrder
    states = {
        "reserved": "待领料|Reserved",
        "running": "生产中|In progress",
        "check": "待质检|Inspection",
        "done": "已完成|Finished",
        "void": "已撤销|Cancelled",
    }
    search = (
        "number",
        "reference",
        "contract__warehouse__code",
        "contract__owner__name",
        "recipe__code",
        "recipe__product__sku",
        "station__code",
    )
    select = (
        "contract__warehouse",
        "contract__owner",
        "recipe__product",
        "station__warehouse",
        "operator__user",
        "finisher__user",
        "reviewer__user",
        "author__user",
    )
    columns = [
        "工单|Order",
        "工位|Station",
        "货主|Owner",
        "作业|Operation",
        "SKU",
        "批数|Runs",
        "交期|Due",
        "状态|Status",
    ]
    order = ("due", "-id")

    def row(self, r):
        return [
            link(r, self.slug),
            c.at_bin(r.station),
            r.contract.owner.name,
            label(plan.OPS[r.operation]),
            r.recipe.product.sku,
            r.runs,
            r.due,
            state(r.state, self.states),
        ]

    def display(self, r):
        inputs = list(kitting.materials(r))
        outputs = list(kitting.outputs(r))
        return page(
            group(
                "加工指令|Instructions",
                [
                    ("来源单号|Reference", r.reference),
                    ("货主|Owner", c.owner(r.contract)),
                    ("物料清单|Bill", link(r.recipe, plan.BILLS)),
                    ("版本|Revision", r.recipe.edition),
                    ("作业说明|Procedure", r.recipe.instructions),
                    ("工位|Station", c.at_bin(r.station)),
                    ("工序|Operation", label(plan.OPS[r.operation])),
                    ("排产人|Planner", r.author.user.username),
                    ("排产依据|Authority", r.evidence),
                    ("领料人|Issued by", r.operator.user.username if r.operator_id else ""),
                    ("领料时间|Issued", stamp(r.started)),
                    ("完工人|Completed by", r.finisher.user.username if r.finisher_id else ""),
                    ("完工时间|Completed", stamp(r.completed)),
                    ("工时（分钟）|Labour minutes", r.minutes),
                    ("完成依据|Record", r.notes),
                    ("损耗|Loss", r.loss),
                    ("检验人|Inspected by", r.reviewer.user.username if r.reviewer_id else ""),
                    ("检验时间|Inspection", stamp(r.released)),
                    ("检验依据|Evidence", r.decision),
                    ("撤销|Cancellation", r.reason),
                ],
            ),
            table(
                "领料指引|Material issue",
                [
                    "货位|Bin",
                    "SKU",
                    "批次|Lot",
                    "库存|Position",
                    "用量|Units",
                    "加工库存|In process",
                    "实扫|Scan",
                ],
                [
                    [
                        c.at_bin(x.position.bin),
                        x.position.lot.product.sku,
                        c.lot_label(x.position.lot),
                        c.stock(x.position),
                        num(x.quantity),
                        c.stock(x.work) if x.work_id else "",
                        x.scan,
                    ]
                    for x in inputs
                ],
            ),
            plan.expected(r.inputs),
            table(
                "实际产出|Actual yield",
                [
                    "SKU",
                    "批次|Lot",
                    "待检库存|Intake",
                    "数量|Units",
                    "质检|Quality",
                    "去向|Destination",
                ],
                [
                    [
                        c.product(x.lot.product),
                        c.lot_label(x.lot),
                        c.stock(x.position),
                        num(x.quantity),
                        label(OUTCOMES[x.outcome]) if x.outcome else "",
                        c.stock(x.target) if x.target_id else "",
                    ]
                    for x in outputs
                ],
            ),
            plan.material_table(r.inputs),
            extra=dict(
                state=r.state,
                runs=r.runs,
                inputs=[
                    dict(
                        id=x.pk,
                        bin=x.position.bin.code,
                        stock=x.position.number,
                        quantity=num(x.quantity),
                    )
                    for x in inputs
                ],
                results=[
                    dict(id=x.pk, lot=x.lot_id, stock=x.position.number, quantity=num(x.quantity))
                    for x in outputs
                ],
            ),
        )

    @command("plan", "测算可加工量|Plan work order", SCOPE, create=True, preview=True, style="ai")
    def preview(self, r, d):
        return plan.preview(d)

    @command(
        "new",
        "安排加工|Reserve materials",
        [
            *SCOPE,
            text("snapshot", "排产版本|Snapshot", 64, readonly=True),
            code("reference", "来源单号|Reference", 120),
            proof(),
        ],
        create=True,
    )
    def new(self, r, d):
        order = plan.reserve(self, d)
        kitting.tasks(self, order)
        return order

    @command("cancel", "撤销排单|Cancel order", [proof()], when=lambda r: r.state == "reserved")
    def cancel(self, r, d):
        kitting.cancel(self, r, d)

    def issue_fields(self, r):
        return [
            AT,
            STATION,
            lines(
                "items",
                "逐行实扫|Scan each material",
                [
                    ref("item", "物料|Material", MATERIAL),
                    code("bin", "原货位实扫|Source bin", 60, scanner=True),
                    SCAN,
                    qty(),
                ],
                hi=300,
                default=[dict(item=x.pk) for x in kitting.materials(r)],
            ),
            proof(),
        ]

    @command(
        "issue",
        "扫码领料|Issue stock",
        "issue_fields",
        when=lambda r: r.state == "reserved",
        style="primary",
    )
    def issue(self, r, d):
        kitting.issue(self, r, d)

    @command(
        "reverse", "原样退料|Return materials", "issue_fields", when=lambda r: r.state == "running"
    )
    def reverse(self, r, d):
        kitting.issue(self, r, d, reverse=True)

    def result_fields(self, r):
        options = plan.flows(r.recipe, r.operation)[1]
        return [
            AT,
            STATION,
            count("minutes", "实际人工分钟|Labour minutes", 1, 1000000),
            lines(
                "results",
                "产出明细|Outputs",
                [ref("product", "商品|Product", PRODUCTS), qty(), *c.TRACK],
                default=[dict(product=p.pk, quantity=num(n * r.runs)) for p, n in options],
            ),
            area("loss", "损耗与处置|Loss and disposition", 300),
            proof(),
        ]

    @command(
        "finish",
        "完工报产|Record yield",
        "result_fields",
        when=lambda r: r.state == "running",
        style="primary",
    )
    def finish(self, r, d):
        kitting.finish(self, r, d)

    def inspection_fields(self, r):
        return [
            AT,
            lines(
                "items",
                "检验明细|Inspection",
                [
                    ref("item", "产出行|Output", RESULT),
                    SCAN,
                    qty(),
                    choice("outcome", "结果|Outcome", OUTCOMES),
                    ref("bin", "入库位|Putaway bin", TARGET),
                    code("target", "实扫入库位|Bin scan", 60, scanner=True),
                    c.PLATE,
                ],
                default=[dict(item=x.pk) for x in kitting.outputs(r)],
            ),
            proof("检验、损耗与处置核验|Inspection, loss and disposition"),
        ]

    @command(
        "inspect",
        "检验入库|Inspect outputs",
        "inspection_fields",
        roles=LEADS,
        when=lambda r: r.state == "check",
        style="primary",
    )
    def inspect(self, r, d):
        kitting.disposition(self, r, d)

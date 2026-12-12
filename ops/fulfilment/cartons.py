# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import LEADS
from ..boards.base import command, group, link, page, register, state, table
from ..boards.forms import Lookup, choice, proof, ref, text
from ..boards.freight import amount_text as num
from ..warehouse import common as c
from . import carton_fit
from . import carton_plan as plan
from . import service as f
from .models import BoxType, Carton
from .stations import CaseActions, OrderActions, history

BOX = ref(
    "box",
    "指定规格|Restrict packaging",
    Lookup(
        BoxType,
        ("code", "number"),
        lambda x: f"{x.code} · {plan.dimensions(x.size)}",
        lambda q, req, r: q.filter(contract=r.contract, state="active"),
    ),
    False,
)


def picked(r):
    return r.state == "picked"


def carton_table(order, live=False):
    boxes = order.cartons.select_related("box").order_by("-plan_id", "seq")
    if live:
        boxes = boxes.filter(plan__state="active")
    if not boxes:
        return None
    return table(
        "包装明细|Cartons",
        [
            "箱号|Carton",
            "序|Sequence",
            "规格|Type",
            "外尺寸 mm|Outer mm",
            "预计 kg|Estimated kg",
            "实测 kg|Actual kg",
            "封识|Seal",
            "状态|State",
        ],
        [
            [
                link(b, plan.CARTONS),
                b.seq,
                b.box.code,
                plan.dimensions(b.box.outer),
                num(b.weight),
                num(b.actual),
                b.seal,
                state(b.state, plan.STATES),
            ]
            for b in boxes
        ],
    )


class PlanActions(OrderActions):
    @command("cartonize", "智能分箱|Plan cartons", [BOX], when=picked, preview=True, style="ai")
    def cartonize(self, r, d):
        return plan.preview(r, d)

    @command(
        "approve-pack",
        "确认分箱|Approve packing",
        [
            BOX,
            choice("strategy", "目标|Strategy", carton_fit.STRATEGIES),
            text("snapshot", "版本|Snapshot", 64, readonly=True),
            proof(),
        ],
        when=picked,
    )
    def approve_plan(self, r, d):
        plan.accept(self, r, d)

    @command(
        "discard-pack",
        "撤回分箱|Cancel carton plan",
        [proof()],
        when=lambda r: r.state == "packing",
        roles=LEADS,
        style="danger",
    )
    def discard(self, r, d):
        plan.discard(self, r, d)


def items(r):
    return r.items.select_related(
        "scan__position__lot", "rule__product", "scan__step__claim__demand"
    ).order_by("pk")


def layout(r, rows):
    return dict(
        inner=list(r.box.size),
        outer=list(r.box.outer),
        parts=[
            dict(
                id=x.pk,
                sku=x.rule.product.sku,
                lot=x.scan.position.lot.number,
                tote=x.scan.position.plate,
                units=num(x.rule.content),
                quantity=num(x.quantity),
                packed=num(x.packed),
                blocks=x.placement,
            )
            for x in rows
        ],
    )


@register
class Cartons(CaseActions):
    title = "装箱作业|Cartons"
    subtitle = "按周转箱复核来源和摆放尺寸，逐箱追踪出货。|Trace tote contents, placement and shipping status."
    slug = plan.CARTONS
    noun = "包装箱|Carton"
    model = Carton
    states = plan.STATES
    select = ("order__contract__warehouse", "order__contract__owner", "plan", "box")
    search = (
        "number",
        "order__number",
        "order__reference",
        "order__recipient",
        "box__code",
        "items__rule__product__sku",
        "items__scan__position__plate",
    )
    filters = {
        "order": "order_id",
        "shipment": "order__shipment_id",
        "customer": "order__contract__owner_id",
        "warehouse": "order__contract__warehouse_id",
    }
    columns = [
        "箱号|Carton",
        "出货单|Order",
        "仓库|Warehouse",
        "货主|Owner",
        "规格|Package",
        "预计 kg|Estimated kg",
        "外尺寸 mm|Outer mm",
        "状态|State",
    ]
    order = ("-order_id", "seq")

    def row(self, r):
        cn = r.order.contract
        return [
            link(r, self.slug),
            link(r.order, f.OUT),
            cn.warehouse.code,
            c.owner(cn),
            r.box.code,
            num(r.weight),
            plan.dimensions(r.box.outer),
            state(r.state, self.states),
        ]

    def display(self, r):
        rows = list(items(r))
        overview = group(
            "包装与交付|Package and destination",
            [
                ("出货单|Order", link(r.order, f.OUT)),
                ("货主|Owner", c.owner(r.order.contract)),
                ("收货方|Recipient", r.order.recipient),
                ("收货地址|Destination", r.order.address),
                ("规格|Package", link(r.box, plan.BOXES, "code")),
                ("内尺寸 mm|Inner mm", plan.dimensions(r.box.size)),
                ("外尺寸 mm|Outer mm", plan.dimensions(r.box.outer)),
                ("皮重 kg|Tare kg", num(r.box.tare)),
                ("预计毛重 kg|Estimated gross kg", num(r.weight)),
                ("限重 kg|Limit kg", num(r.box.limit)),
                ("实重 kg|Measured kg", num(r.actual)),
                ("差异说明|Variance", r.gap),
                ("包装位|Pack bin", c.at_bin(r.station) if r.station_id else ""),
                ("待发位|Staging", c.at_bin(r.staged) if r.staged_id else ""),
                ("封识|Seal", r.seal),
                ("指令|Instruction", r.plan.evidence),
            ],
        )
        products = table(
            "按拣选实绩装箱|Pack from picks",
            [
                "行|Line",
                "SKU",
                "库存|Stock",
                "周转箱|Tote",
                "批次|Lot",
                "计划|Planned",
                "实装|Packed",
                "规则|Rule",
            ],
            [
                [
                    x.scan.step.claim.demand.line,
                    c.product(x.rule.product),
                    c.stock(x.scan.position),
                    x.scan.position.plate,
                    c.lot_label(x.scan.position.lot),
                    num(x.quantity),
                    num(x.packed),
                    link(x.rule, plan.RULES),
                ]
                for x in rows
            ],
        )
        placements = table(
            "建议摆放 · 长宽高|Layout · length, width, height",
            ["SKU", "批次|Lot", "起点 mm|Origin mm", "单元 mm|Unit mm", "排列|Grid"],
            [
                [
                    x.rule.product.sku,
                    x.scan.position.lot.number,
                    *[plan.dimensions(v[k]) for k in ("at", "unit", "grid")],
                ]
                for x in rows
                for v in x.placement
            ],
        )
        return page(
            overview,
            products,
            placements,
            history(r.shipping),
            extra=dict(
                state=r.state,
                layout=layout(r, rows),
                actual=num(r.actual),
                expected=num(r.weight),
                seal=r.seal,
            ),
            prints=[
                dict(
                    title=["装箱清单", "Packing list"],
                    code=r.number,
                    sections=[overview, products, placements],
                    footer=["装箱前请现场核对", "Verify at packing station"],
                )
            ]
            if r.state != "void"
            else [],
        )

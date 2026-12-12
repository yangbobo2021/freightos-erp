# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..boards.base import (
    command,
    external,
    group,
    label,
    link,
    note,
    page,
    register,
    stamp,
    state,
    table,
)
from ..boards.forms import choice, code, count, flag, instant, lines, location, proof, ref, text
from ..boards.freight import JOBS, qty
from ..boards.freight import amount_text as num
from ..models import Role
from ..supply import service as orders
from ..supply.catalog import PRODUCTS
from ..warehouse import common as c
from . import allocation
from . import return_board as rma
from . import service as f
from .cartons import PlanActions, carton_table
from .models import Fulfilment
from .stations import document, history, summary
from .waves import wave_history

WRITERS = (*c.STORE, Role.OPS, Role.SERVICE)
CONTRACT = ref("contract", "仓储协议|Storage contract", c.CONTRACTS)
REFERENCE = text("reference", "货主出货编号|Release reference")
CLAIMS = {
    "reserved": "预留|Reserved",
    "released": "已解除|Released",
    "picked": "已拣|Picked",
    "packed": "已包装|Packed",
    "sent": "已出库|Dispatched",
}


def new_fields(sale=None):
    initial = []
    if sale:
        for line in orders.items(sale):
            n = orders.uncommitted(line)
            if n:
                initial.append(dict(line=line.line, product=line.product_id, quantity=num(n)))
    return [
        CONTRACT,
        REFERENCE,
        text("channel", "来源渠道|Channel", 60, default=sale.channel if sale else None),
        choice(
            "kind",
            "出货类型|Order type",
            {k: v for k, v in f.KINDS.items() if k != "replacement"},
            default="standard",
        ),
        count("priority", "优先级 · 1 最高|Priority · 1 first", 1, 9, default=5),
        text("recipient", "收货方|Recipient", 180, default=sale.buyer.name if sale else None),
        location("destination", "目的地|Destination", default=sale.destination if sale else None),
        text("address", "收货地址|Delivery address", 400),
        text("carrier", "承运方|Carrier"),
        text("service", "服务|Service"),
        ref("shipment", "出运单票|Shipment", JOBS, False),
        instant("release_after", "最早交运|Earliest dispatch"),
        instant("due", "交付时限|Delivery deadline"),
        lines(
            "items",
            "出货明细|Outbound lines",
            [
                code("line", "行号|Line", 24),
                ref("product", "货主商品|Owned product", PRODUCTS),
                qty(),
                text("batch", "限定批号|Required batch", 100, False),
                text("serial", "限定序号|Required serial", 100, False),
                text("zone", "限定库区|Required zone", 60, False),
                count(
                    "min_days", "交付时剩余效期天数|Days of life on delivery", 0, 36500, default=0
                ),
                flag("cases", "仅整包装|Whole packs only"),
                flag("single", "限同批|Single lot"),
            ],
            default=initial,
        ),
        proof("货主指令|Owner instruction"),
    ]


def reservable(r):
    return r.state in f.RESERVABLE


@register
class Outbound(PlanActions):
    model = Fulfilment
    slug = f.OUT
    title = "出货指令|Outbound orders"
    subtitle = "核对销售余量，比较多仓库存并处理缺货。|Compare eligible stock by site, reserve and manage shortages."
    noun = "出货指令|Outbound order"
    states = f.STATUS
    select = (
        "contract__warehouse",
        "contract__owner",
        "sale",
        "shipment",
        "author__user",
        "split_from",
    )
    filters = {
        "customer": "contract__owner_id",
        "warehouse": "contract__warehouse_id",
        "shipment": "shipment_id",
        "channel": "channel",
        "sale": "sale_id",
        "product": "items__product_id",
    }
    search = (
        "number",
        "reference",
        "channel",
        "recipient",
        "carrier",
        "contract__warehouse__code",
        "contract__owner__name",
        "sale__number",
        "shipment__number",
        "items__product__sku",
        "items__serial",
        "items__batch",
    )
    columns = [
        "出货指令|Order",
        "仓库|Warehouse",
        "货主|Owner",
        "渠道|Channel",
        "收货方|Recipient",
        "目的地|Destination",
        "优先|Priority",
        "交期|Due",
        "状态|State",
    ]
    order = ("priority", "due", "pk")

    def row(self, r):
        return [
            link(r, self.slug, hint=r.reference),
            c.at_site(r.contract.warehouse),
            c.owner(r.contract),
            r.channel,
            r.recipient,
            r.destination,
            r.priority,
            stamp(r.due),
            state(r.state, self.states),
        ]

    def request_return_fields(self, r):
        return rma.request_fields(r)

    @command(
        "return",
        "申请退换|Request return",
        "request_return_fields",
        roles=rma.REQUEST,
        when=lambda r: r.state in ("sent", "delivered"),
    )
    def request_return(self, r, d):
        return rma.s.apply(self, r, d)

    def display(self, r):
        cn = r.contract
        items = list(f.demands(r))
        claims = list(f.claims(r))
        plans = list(r.plans.order_by("-pk").select_related("event", "actor__user"))
        manifest = carton_table(r)
        totals = summary(r)
        warnings = []
        if r.state == "partial":
            warnings.append(
                note(
                    "仍有缺货。可先拆分待补单，或补货后重新分配。|Short stock. Split a backorder or reserve after replenishment.",
                    "warning",
                )
            )
        if any(x.position.lot.state == "hold" and x.state != "released" for x in claims):
            warnings.append(
                note("已分配货物涉及冻结，请核对库存限制。|Allocated stock on hold.", "warning")
            )
        return page(
            group(
                "出货与运输|Fulfilment",
                [
                    ("货主|Owner", c.owner(cn)),
                    ("仓库|Warehouse", c.at_site(cn.warehouse)),
                    ("合同|Contract", link(cn, c.TERMS)),
                    ("出库顺序|Policy", label(c.POLICIES[cn.policy])),
                    ("出货编号|Reference", r.reference),
                    ("渠道|Channel", r.channel),
                    ("类型|Kind", label(f.KINDS[r.kind])),
                    ("优先级|Priority", r.priority),
                    ("销售订单|Sales order", link(r.sale, "orders") if r.sale else ""),
                    ("单票|Shipment", external(r.shipment, "shipments") if r.shipment else ""),
                    (
                        "补发来源|Exchange for",
                        link(r.exchange_for, rma.s.SLUG) if r.exchange_for_id else "",
                    ),
                    ("原指令|Original", link(r.split_from, self.slug) if r.split_from else ""),
                    ("收货方|Recipient", r.recipient),
                    ("目的地|Destination", r.destination),
                    ("地址|Address", r.address),
                    ("承运方|Carrier", r.carrier),
                    ("服务|Service", r.service),
                    ("最早交运|Release", stamp(r.release_after)),
                    ("交期|Due", stamp(r.due)),
                    ("实际交运|Sent", stamp(r.dispatched_at)),
                    ("交付日|Delivered", r.delivered_on),
                    ("登记人|Author", r.author.user.username),
                    ("依据|Instruction", r.evidence),
                    ("结案|Closure", r.closure),
                ],
            ),
            table(
                "出货行|Demand",
                [
                    "行|Line",
                    "SKU",
                    "原始|Requested",
                    "本单|Current",
                    "已配|Allocated",
                    "待配|Open",
                    "单位|Unit",
                    "批号|Batch",
                    "序列|Serial",
                    "区|Zone",
                    "余效天|Life days",
                    "整包|Packs",
                    "同批|One lot",
                ],
                [
                    [
                        x.line,
                        c.product(x.product),
                        num(x.requested),
                        num(x.quantity),
                        num(x.allocated),
                        num(x.quantity - x.allocated),
                        x.product.uom,
                        x.batch,
                        x.serial,
                        x.zone,
                        x.min_days,
                        "✓" if x.cases else "",
                        "✓" if x.single else "",
                    ]
                    for x in items
                ],
            ),
            table(
                "库存分配|Stock claims",
                [
                    "行|Line",
                    "SKU",
                    "库存|Stock",
                    "来源位|Source bin",
                    "批次|Lot",
                    "到期|Expiry",
                    "数量|Quantity",
                    "状态|State",
                    "依据|Evidence",
                ],
                [
                    [
                        x.demand.line,
                        x.demand.product.sku,
                        c.stock(x.position),
                        c.at_bin(x.position.bin),
                        c.lot_label(x.position.lot),
                        x.position.lot.expiry,
                        num(x.quantity),
                        state(x.state, CLAIMS),
                        x.reason,
                    ]
                    for x in claims
                ],
            ),
            wave_history(r),
            totals,
            manifest,
            history(r.shipping),
            rma.history(r),
            allocation.report(plans[0].details) if plans and r.state in f.RESERVABLE else None,
            table(
                "分配历史|Allocation history",
                [
                    "时间|At",
                    "仓库|Warehouse",
                    "策略|Policy",
                    "流水|Stock event",
                    "经办|Actor",
                    "依据|Evidence",
                ],
                [
                    [
                        stamp(x.created_at),
                        x.details["site"],
                        x.details["policy"].upper(),
                        link(x.event, c.EVENTS) if x.event else "",
                        x.actor.user.username,
                        x.evidence,
                    ]
                    for x in plans
                ],
            ),
            table(
                "拆分待补|Backorders",
                ["指令|Order", "编号|Reference", "进度|State"],
                [
                    [link(v, self.slug), v.reference, state(v.state, self.states)]
                    for v in r.backorders.all()
                ],
            )
            if r.backorders.exists()
            else None,
            extra=dict(
                state=r.state,
                contract=cn.pk,
                shipment=r.shipment_id,
                delivered=r.delivered_on,
                items=[
                    dict(
                        id=x.pk,
                        line=x.line,
                        product=x.product_id,
                        quantity=num(x.quantity),
                        allocated=num(x.allocated),
                    )
                    for x in items
                ],
                claims=[
                    dict(id=x.pk, position=x.position_id, quantity=num(x.quantity), state=x.state)
                    for x in claims
                ],
                latest=plans[0].details if plans else None,
            ),
            notes=warnings,
            prints=document(r, totals, carton_table(r, True)) if totals else [],
        )

    @command(
        "new",
        "新增出货指令|New outbound order",
        new_fields(),
        roles=WRITERS,
        create=True,
        style="primary",
    )
    def new(self, r, d):
        return f.create(self, d)

    @command("plan", "多仓分配建议|Compare allocations", when=reservable, style="ai", preview=True)
    def plan(self, r, d):
        return allocation.compare(r)

    @command(
        "reserve",
        "确认库存分配|Confirm reservations",
        [CONTRACT, text("snapshot", "方案指纹|Plan digest", 64, readonly=True), proof()],
        when=reservable,
    )
    def reserve(self, r, d):
        allocation.reserve(self, r, d)

    @command(
        "split",
        "拆分待补单|Split backorder",
        [REFERENCE, proof()],
        when=lambda r: r.state == "partial",
    )
    def split(self, r, d):
        return f.split(self, r, d)

    @command(
        "unreserve",
        "解除分配|Release stock",
        [proof()],
        when=lambda r: r.state in ("partial", "reserved"),
        style="danger",
    )
    def release(self, r, d):
        f.unreserve(self, r, d)

    @command(
        "void",
        "撤销出货|Void order",
        [proof()],
        when=lambda r: r.state in f.PRE_PICK,
        roles=WRITERS,
        style="danger",
    )
    def void(self, r, d):
        f.unreserve(self, r, d, void=True)

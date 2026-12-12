# SPDX-FileCopyrightText: 2026 yangbobo2021

from django.utils import timezone

from ..access import LEADS, revise
from ..boards.base import (
    command,
    external,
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
from ..boards.forms import Lookup, choice, code, flag, instant, lines, number, proof, ref, text
from ..boards.freight import JOBS, ensure, qty
from ..boards.freight import amount_text as num
from ..controls.registers import REVIEW
from ..entries.validation import attrs
from ..models import Role
from ..supply.catalog import PRODUCTS
from ..supply.dispatch import against
from ..supply.models import Allocation
from . import common as c
from . import crossdock, slotting
from . import incoming as serve
from .models import GoodsReceipt, InboundNotice, NoticeLine
from .openings import BOND
from .stock import list_positions

ASN = serve.NOTICES
RECEIVE = serve.RECEIPTS
ALLOCATION = Lookup(
    Allocation,
    ("dispatch__number", "dispatch__shipment__number", "line__order__number", "line__product__sku"),
    lambda x: x.dispatch.shipment.number + " · " + against(x.line.order, x),
    lambda q, req, obj: q.filter(
        dispatch__state__in=("loaded", "delivered"), actual__gt=0
    ).select_related("dispatch__shipment", "line__order", "line__product"),
)
LINE = Lookup(
    NoticeLine,
    ("line", "product__name", "product__sku", "product__barcode"),
    lambda x: f"{x.line} · {x.product.sku} · {num(x.received)} / {num(x.quantity)} {x.product.uom}",
    lambda q, req, obj: q.filter(notice=obj).select_related("product"),
)
RECEIPT_COLUMNS = [
    "收货单|Receipt",
    "预报|Notice",
    "货主|Owner",
    "商品|Product",
    "实收|Actual",
    "接收|Accepted",
    "拒收|Rejected",
    "上架及越库|Stowed or transferred",
    "差异|Issues",
    "进度|Status",
]
AT = instant("at", "实际时间|Effective time")
REFERENCE = code("reference", "凭据号|Reference", 120)


def issue_list(flags):
    return (
        [
            "、".join(serve.FLAGS[x].split("|")[0] for x in flags),
            ", ".join(serve.FLAGS[x].split("|")[1] for x in flags),
        ]
        if flags
        else ""
    )


def receipt_row(r):
    return [
        link(r, RECEIVE),
        link(r.line.notice, ASN),
        c.owner(r.lot.contract),
        c.product(r.lot.product),
        num(r.quantity),
        num(r.accepted),
        num(r.rejected),
        num(r.stowed),
        issue_list(r.flags),
        state(r.state, Receipts.states),
    ]


def active(r):
    return r.state == "arrived"


@register
class Notices(c.StockBoard):
    model = InboundNotice
    slug = ASN
    title = "进仓预报|Inbound notices"
    subtitle = "从实装或货主通知安排进仓，逐批追踪短溢、质检和上架。|Reconcile expected deliveries with actual receipts."
    noun = "进仓单|Notice"
    states = {
        "expected": "待到仓|Expected",
        "arrived": "收货中|Receiving",
        "review": "差异复核|Review",
        "closed": "已结案|Closed",
        "void": "已撤销|Void",
    }
    columns = [
        "预报|ASN",
        "仓库|Site",
        "货主|Owner",
        "客户参考|Reference",
        "单票|Shipment",
        "到仓窗口|Expected",
        "承运方|Carrier",
        "进度|Status",
    ]
    search = (
        "number",
        "reference",
        "shipment__number",
        "contract__owner__name",
        "contract__warehouse__code",
        "carrier",
        "vehicle",
        "vendor",
        "items__product__sku",
    )
    filters = {
        "customer": "contract__owner_id",
        "warehouse": "contract__warehouse_id",
        "shipment": "shipment_id",
        "contract": "contract_id",
        "product": "items__product_id",
    }
    select = (
        "contract__warehouse",
        "contract__owner",
        "shipment",
        "author__user",
        "reviewer__user",
    )
    writers = (*c.STORE, Role.OPS, Role.SERVICE)

    def row(self, r):
        return [
            link(r, ASN),
            c.at_site(r.contract.warehouse),
            c.owner(r.contract),
            r.reference,
            external(r.shipment, "shipments") if r.shipment_id else "",
            stamp(r.expected),
            r.carrier,
            state(r.state, self.states),
        ]

    def overview(self, q):
        return page(
            metrics=[
                ("待到仓|Expected", q.filter(state="expected").count()),
                ("逾窗未到|Overdue", q.filter(state="expected", until__lt=timezone.now()).count()),
                ("收货中|Receiving", q.filter(state="arrived").count()),
                ("待差异复核|Review", q.filter(state="review").count()),
            ]
        )

    def display(self, r):
        items = list(serve.lines(r))
        rows = []
        for item in items:
            actual = list(item.receipts.all())
            rows.append(
                [
                    item.line,
                    c.product(item.product),
                    item.batch,
                    num(item.quantity),
                    num(item.received),
                    num(item.received - item.quantity),
                    num(sum(x.accepted for x in actual)),
                    num(sum(x.rejected for x in actual)),
                    num(sum(x.stowed for x in actual)),
                    item.product.uom,
                    link(item.allocation.dispatch, "dispatches") if item.allocation_id else "",
                ]
            )
        receipts = GoodsReceipt.objects.filter(line__notice=r).select_related(
            "line__notice", "lot__contract__owner", "lot__product"
        )
        return page(
            group(
                "到仓|Arrival",
                [
                    ("协议|Contract", link(r.contract, c.TERMS)),
                    ("货主|Owner", c.owner(r.contract)),
                    ("仓库|Site", c.at_site(r.contract.warehouse)),
                    ("预报号|Reference", r.reference),
                    ("单票|Shipment", external(r.shipment, "shipments") if r.shipment_id else ""),
                    ("发货方|Supplier", r.vendor),
                    ("承运方|Carrier", r.carrier),
                    ("月台|Dock", r.dock),
                    ("车牌或箱号|Equipment", r.vehicle),
                    ("预计|From", stamp(r.expected)),
                    ("最晚|To", stamp(r.until)),
                    ("到仓|Arrival", stamp(r.arrived)),
                    ("预报依据|Notice", r.evidence),
                    ("到仓凭据|Arrival evidence", r.arrival),
                    ("结案意见|Reconciliation", r.close_reason),
                    ("复核结论|Decision", r.decision),
                    ("撤回依据|Withdrawal", r.reason),
                ],
            ),
            table(
                "分行核对|Line reconciliation",
                [
                    "行|Line",
                    "商品|Product",
                    "批号|Batch",
                    "预报|Expected",
                    "实收|Actual",
                    "差异|Delta",
                    "接收|Accepted",
                    "拒收|Rejected",
                    "上架及越库|Stowed or transferred",
                    "单位|Unit",
                    "发运|Dispatch",
                ],
                rows,
            ),
            table(
                "实收批次|Receipts",
                RECEIPT_COLUMNS,
                [receipt_row(x) for x in receipts.order_by("-pk")[:100]],
            ),
            metrics=[
                ("预报行|Lines", len(items)),
                ("未收齐|Short lines", sum(x.received < x.quantity for x in items)),
                ("溢收行|Over lines", sum(x.received > x.quantity for x in items)),
                ("待质检或上架|Open work", receipts.exclude(state="done").count()),
            ],
            extra=dict(
                lines=[attrs(x, ("pk", "line", "quantity", "received")) for x in items],
                flags=serve.discrepancies(r),
                state=r.state,
            ),
        )

    @command(
        "load",
        "从实装预报|Use actual loads",
        [
            ref("contract", "仓储协议|Contract", c.CONTRACTS),
            ref("shipment", "到仓单票|Shipment", JOBS),
        ],
        create=True,
        preview=True,
        roles=writers,
    )
    def load(self, r, d):
        contract = d["contract"]
        job = d["shipment"]
        serve.has_job(contract, job)
        options = []
        rows = []
        for a in serve.allocations(job).order_by("pk"):
            n = serve.remaining(a)
            if n:
                rows.append(
                    [
                        link(a.dispatch, "dispatches"),
                        link(a.line.order, "orders"),
                        a.line.line,
                        a.line.product.sku,
                        num(a.actual),
                        num(n),
                    ]
                )
                options.append(
                    dict(
                        line=str(len(options) + 1),
                        quantity=num(n),
                        product=a.line.product_id,
                        allocation=a.pk,
                    )
                )
        ensure(0 < len(rows) <= 100, "无可预报实装余量或超过百行，请分批核对。")
        return suggestions(
            "new",
            [
                option(
                    "按实装可收量预报|Notify remaining quantity",
                    job.number,
                    dict(contract=contract.pk, shipment=job.pk, vendor=job.shipper, items=options),
                    [
                        table(
                            "原始订单|Source orders",
                            [
                                "发运|Dispatch",
                                "订单|Order",
                                "行|Line",
                                "SKU",
                                "实装|Loaded",
                                "可收|Available",
                            ],
                            rows,
                        )
                    ],
                )
            ],
            "扣除其他预报和已结案实收。|Subtract existing notices and actuals on closed receipts.",
        )

    @command(
        "new",
        "登记预报|New inbound notice",
        [
            ref("contract", "仓储协议|Storage contract", c.CONTRACTS),
            REFERENCE,
            ref("shipment", "到仓单票|Shipment", JOBS, False),
            text("vendor", "发货方|Supplier", 180),
            text("carrier", "承运方|Carrier", 160),
            instant("expected", "到仓窗口起|From"),
            instant("until", "到仓窗口止|Through"),
            code("dock", "月台|Dock", 60, False),
            lines(
                "items",
                "预报明细|Expected lines",
                [
                    code("line", "行号|Line", 32),
                    ref("product", "商品|Product", PRODUCTS),
                    qty(),
                    text("batch", "预报批号|Batch", 100, False),
                    ref("allocation", "订单实装行|Loaded line", ALLOCATION, False),
                ],
            ),
            proof("货主指令或装箱单|Owner instruction or packing list"),
        ],
        create=True,
        roles=writers,
        style="primary",
    )
    def new(self, r, d):
        return serve.create(self, d)

    @command(
        "arrive",
        "核对到仓|Record arrival",
        [AT, text("vehicle", "车牌或箱号|Vehicle or container"), proof()],
        when=lambda r: r.state == "expected",
        style="primary",
    )
    def arrive(self, r, d):
        serve.arrive(self, r, d)

    @command(
        "cancel",
        "撤销预报|Withdraw notice",
        [proof()],
        when=lambda r: r.state in ("expected", "arrived"),
        roles=writers,
    )
    def cancel(self, r, d):
        ensure(not hasattr(r, "transfer"), "在途预报不能单独撤回。")
        ensure(not r.items.filter(received__gt=0).exists(), "已实收，不能撤销。")
        revise(r, state="void", reason=d["evidence"])
        serve.tasks(self, r)

    @command(
        "receive",
        "登记收货|Receive goods",
        [
            ref("line", "预报行|Notice line", LINE),
            REFERENCE,
            AT,
            ref(
                "bin",
                "收货位|Receiving bin",
                c.bins("receive", "check", warehouse=lambda r: r.contract.warehouse),
            ),
            text("scan", "实扫条码或货号|Scanned barcode or SKU", 180, scanner=True),
            qty(),
            *c.TRACK,
            c.PLATE,
            ref("bond", "入区批次|Supervised lot", BOND, False),
            number("temperature", "实测 °C|Measured °C", -273, 999, 2, required=False),
            flag("damaged", "残损|Damage"),
            text("variance", "差异与现场记录|Discrepancy", 300, False),
            proof("理货和收货凭证|Tally and receipt"),
        ],
        when=lambda r: active(r) and not hasattr(r, "transfer"),
        style="primary",
    )
    def receive(self, r, d):
        return serve.receive(self, r, d)

    @command(
        "finish",
        "结案核对|Reconcile",
        [proof("短溢、拒收及货主确认|Discrepancies and owner acknowledgement")],
        when=active,
    )
    def finish(self, r, d):
        serve.finish(self, r, d)

    @command(
        "review",
        "复核差异|Review discrepancies",
        [choice("decision", "结论|Decision", REVIEW), proof()],
        when=lambda r: r.state == "review",
        roles=LEADS,
        style="primary",
    )
    def review(self, r, d):
        serve.review(self, r, d)


def stow(r):
    return r.state == "stow"


@register
class Receipts(crossdock.CrossActions):
    model = GoodsReceipt
    slug = RECEIVE
    title = "质检与上架|Quality & putaway"
    subtitle = "逐批核实实收差异、隔离不合格品并推荐适合的货位。|Reconcile receipts, segregate exceptions and suggest slots."
    noun = "收货单|Receipt"
    select = (
        "line__notice__shipment",
        "lot__contract__owner",
        "lot__contract__warehouse",
        "lot__product",
        "inspector__user",
        "receiver__user",
        "position__bin",
    )
    states = {"pending": "待质检|Inspection", "stow": "待上架|Putaway", "done": "已完成|Done"}
    columns = RECEIPT_COLUMNS
    search = (
        "number",
        "reference",
        "line__notice__number",
        "lot__number",
        "lot__product__sku",
        "lot__serial",
        "lot__batch",
        "lot__product__barcode",
        "lot__contract__owner__name",
        "position__plate",
    )
    filters = {
        "warehouse": "lot__contract__warehouse_id",
        "customer": "lot__contract__owner_id",
        "shipment": "line__notice__shipment_id",
        "notice": "line__notice_id",
        "product": "lot__product_id",
        "lot": "lot_id",
    }

    def row(self, r):
        return receipt_row(r)

    def display(self, r):
        n = r.line.notice
        decisions = r.putaways.select_related("event__actor__user").order_by("pk")
        bins = {
            x.pk: x.code
            for x in r.lot.contract.warehouse.bins.filter(
                pk__in={y["bin"] for x in decisions for y in x.actual + x.recommendation}
            )
        }

        def chosen(items):
            return " · ".join(bins.get(x["bin"], "?") + " × " + x["quantity"] for x in items)

        return page(
            group(
                "点收与质检|Tally and inspection",
                [
                    ("进仓预报|Notice", link(n, ASN)),
                    ("单票|Shipment", external(n.shipment, "shipments") if n.shipment_id else ""),
                    ("行号|Line", r.line.line),
                    ("货主|Owner", c.owner(r.lot.contract)),
                    ("商品|Product", c.product(r.lot.product)),
                    ("批次|Lot", c.lot_label(r.lot)),
                    ("收货依据|Reference", r.reference),
                    ("实扫标识|Scanned", r.scan),
                    ("收货|Received", stamp(r.at)),
                    ("实测 °C|Measured °C", num(r.temperature)),
                    ("收货人|Receiver", r.receiver.user.username),
                    ("凭据|Tally", r.evidence),
                    ("差异|Exceptions", issue_list(r.flags)),
                    ("现场记录|Details", r.variance),
                    ("质检|Inspected", stamp(r.inspected)),
                    ("质检人|Inspector", r.inspector.user.username if r.inspector_id else ""),
                    ("质检依据|Result", r.result),
                ],
            ),
            crossdock.history(r),
            list_positions(r.lot.positions.filter(state="active").select_related(*c.ACTIVE)[:100]),
            table(
                "上架决定|Putaway decisions",
                [
                    "流水|Event",
                    "时间|At",
                    "方法|Method",
                    "建议|Proposed",
                    "实际|Actual",
                    "更改依据|Reason",
                    "经办|Operator",
                ],
                [
                    (
                        link(x.event, c.EVENTS),
                        stamp(x.event.at),
                        label(slotting.MANUAL[x.method]),
                        chosen(x.recommendation),
                        chosen(x.actual),
                        x.reason,
                        x.event.actor.user.username,
                    )
                    for x in decisions
                ],
            ),
            notes=[
                note(
                    "请由另一位有权人员核实到货差异。|A second operator must inspect exceptions.",
                    "warn",
                )
            ]
            if r.flags and r.state == "pending"
            else [],
            metrics=[
                ("实收|Received", num(r.quantity)),
                ("合格|Accepted", num(r.accepted)),
                ("隔离|Rejected", num(r.rejected)),
                ("上架及越库|Stowed or cross-docked", num(r.stowed)),
            ],
            extra={
                **attrs(
                    r,
                    (
                        "state",
                        "quantity",
                        "accepted",
                        "rejected",
                        "stowed",
                        "lot_id",
                        "position_id",
                        "flags",
                    ),
                ),
                "plans": len(decisions),
            },
        )

    @command(
        "inspect",
        "质检判定|Inspect",
        [
            AT,
            qty("accepted", "合格数量|Accepted units", lo=0),
            ref(
                "reject_bin",
                "其余隔离货位|Quarantine for remainder",
                c.bins("hold", warehouse=lambda r: r.lot.contract.warehouse),
                False,
            ),
            text("reject_plate", "隔离容器标签|Quarantine plate", 80, False),
            proof("检查结果与处置依据|Inspection and handling decision"),
        ],
        when=lambda r: r.state == "pending",
        style="primary",
    )
    def inspect(self, r, d):
        serve.inspect(self, r, d)

    @command("plan", "智能上架|Suggest bins", when=stow, style="ai", preview=True)
    def plan(self, r, d):
        return slotting.plan(r)

    @command(
        "putaway",
        "确认上架|Confirm putaway",
        [
            choice("method", "方法|Method", slotting.MANUAL, default="manual"),
            text("snapshot", "方案签名|Snapshot", 64, False, readonly=True),
            AT,
            lines(
                "places",
                "实际上架|Actual placement",
                [
                    ref(
                        "bin",
                        "货位|Bin",
                        c.bins("reserve", "pick", warehouse=lambda r: r.lot.contract.warehouse),
                    ),
                    qty(),
                    c.PLATE,
                ],
                hi=40,
            ),
            text("reason", "人工选位或调整依据|Override reason", 300, False),
            proof("上架扫描或交接凭据|Scan or putaway evidence"),
        ],
        when=stow,
        style="primary",
    )
    def putaway(self, r, d):
        slotting.apply(self, r, d)

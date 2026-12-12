# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..access import LEADS
from ..boards.base import command, group, label, link, note, page, register, stamp, state, table
from ..boards.forms import Lookup, code, flag, instant, lines, number, proof, ref, text
from ..boards.freight import amount_text as num
from ..boards.freight import qty
from ..bonded.boards import MODES
from ..bonded.models import BondMove
from ..entries.validation import attrs
from . import common as c
from . import transit as t
from .incoming import NOTICES
from .models import StockEvent, StockTransfer, TransferItem

MOVES = Lookup(
    BondMove,
    ("number", "reference", "lot__number", "lot__product__sku"),
    lambda r: f"{r.number} · {r.lot.number} · {r.kind} · {num(r.quantity)} {r.lot.product.uom}",
    lambda q, req, obj: (
        q.filter(state="approved", lot__physical__isnull=False)
        .exclude(stock_orders__state__in=("reserved", "away", "done"))
        .select_related("lot__product")
        .distinct()
    ),
)
ITEMS = Lookup(
    TransferItem,
    ("position__number", "position__lot__serial", "position__lot__product__sku", "away__plate"),
    lambda x: (
        f"{x.position.number} · {x.position.lot.product.sku} · {num(x.remaining)} · {x.away.plate if x.away_id else x.position.bin.code}"
    ),
    lambda q, req, obj: q.filter(transfer=obj).select_related(
        "position__lot__product", "position__bin", "away"
    ),
)
ITEM = ref("item", "库存行|Stock line", ITEMS)
AT = instant("at", "实际交接|Handover at")
SCAN = text("scan", "实扫库存号、商品或序列标识|Scan label, SKU or serial", 180, scanner=True)


def away(r):
    return r.state == "away"


def mode(r):
    return label(MODES[r.kind] if r.move_id else "普通调拨|Stock transfer")


@register
class Transfers(c.StockBoard):
    slug = t.SLUG
    model = StockTransfer
    title = "调拨与监管交接|Transfers & supervised exits"
    subtitle = "按库存行预留、扫码发运、在途核对和签收。|Reserve, dispatch, trace and receive physical stock."
    noun = "交接单|Transfer"
    columns = [
        "交接单|Transfer",
        "类型|Type",
        "货主|Owner",
        "原仓|Source",
        "调入仓|Destination",
        "参考号|Reference",
        "预定到达|Due",
        "状态|State",
    ]
    select = (
        "contract__warehouse",
        "contract__owner",
        "target__warehouse",
        "transit",
        "move__lot",
        "move__intake",
        "notice",
        "author__user",
        "dispatched__user",
    )
    states = {
        "reserved": "已预留|Reserved",
        "away": "在途|In transit",
        "done": "已交接|Transferred",
        "void": "撤回|Withdrawn",
    }
    search = (
        "number",
        "reference",
        "contract__warehouse__code",
        "contract__owner__name",
        "target__warehouse__code",
        "vehicle",
        "move__number",
        "items__position__lot__product__sku",
        "items__position__lot__serial",
    )
    filters = {
        "customer": "contract__owner_id",
        "warehouse": ("contract__warehouse_id", "target__warehouse_id"),
        "shipment": "move__lot__cargo__shipment_id",
        "contract": ("contract_id", "target_id"),
        "product": "items__position__lot__product_id",
        "lot": "items__position__lot_id",
    }

    def row(self, r):
        return [
            link(r, self.slug),
            mode(r),
            c.owner(r.contract),
            c.at_site(r.contract.warehouse),
            c.at_site(r.target.warehouse) if r.target_id else "",
            r.reference,
            stamp(r.due),
            state(r.state, self.states),
        ]

    def overview(self, q):
        return page(
            metrics=[
                ("待发|Pending", q.filter(state="reserved").count()),
                ("在途|En route", q.filter(state="away").count()),
                ("已过期|Overdue", q.filter(state="away", due__lt=timezone.now()).count()),
            ]
        )

    def display(self, r):
        rows = list(t.lines(r))
        warnings = []
        if r.state == "away" and r.move_id and not r.move.finished_at:
            warnings.append(
                note(
                    "请等待关务核实调入或暂离返还。|Await customs acknowledgement of receipt or return.",
                    "warn",
                )
            )
        return page(
            group(
                "指令与实绩|Instruction and actuals",
                [
                    ("来源|Source", c.at_site(r.contract.warehouse)),
                    ("货主|Owner", c.owner(r.contract)),
                    ("类型|Operation", mode(r)),
                    ("指令|Reference", r.reference),
                    ("调往|Destination", c.at_site(r.target.warehouse) if r.target_id else ""),
                    ("在途位|Transit bin", c.at_bin(r.transit) if r.transit_id else ""),
                    ("到仓单|Inbound", link(r.notice, NOTICES) if r.notice_id else ""),
                    ("监管指令|Supervised move", r.move.number if r.move_id else ""),
                    ("入区批次|Supervised lot", r.move.lot.number if r.move_id else ""),
                    ("承运或接收方|Operator", r.carrier),
                    ("车辆或交接标识|Vehicle or receipt", r.vehicle),
                    ("发运|Departure", stamp(r.sent)),
                    ("到期|Due", stamp(r.due)),
                    ("完成|Finished", stamp(r.finished)),
                    ("经办|Operator", r.author.user.username),
                    ("出库人|Dispatched by", r.dispatched.user.username if r.dispatched_id else ""),
                    ("依据|Evidence", r.evidence),
                    ("撤回|Withdrawal", r.reason),
                ],
            ),
            table(
                "分行交接|Custody lines",
                [
                    "来源|Source",
                    "SKU",
                    "原位|Bin",
                    "批号|Batch",
                    "序列|Serial",
                    "原数|Ordered",
                    "已交接|Received",
                    "核损|Lost",
                    "未交接|Open",
                    "在途|Trace",
                    "在途标签|Transfer plate",
                    "差异依据|Reason",
                ],
                [
                    (
                        c.stock(x.position),
                        c.product(x.position.lot.product),
                        c.at_bin(x.position.bin),
                        x.position.lot.batch,
                        x.position.lot.serial,
                        num(x.quantity),
                        num(x.received),
                        num(x.lost),
                        num(x.remaining),
                        c.stock(x.away) if x.away_id else "",
                        x.away.plate if x.away_id else "",
                        x.shortfall,
                    )
                    for x in rows
                ],
            ),
            table(
                "库存操作|Journal",
                ["流水|Event", "类型|Activity", "时间|Time", "经办|Operator", "依据|Evidence"],
                [
                    (
                        link(ev, c.EVENTS),
                        label(c.KINDS[ev.kind]),
                        stamp(ev.at),
                        ev.actor.user.username,
                        ev.evidence,
                    )
                    for ev in StockEvent.objects.filter(
                        workspace=self.ws, source=self.slug, related=r.pk
                    )
                    .select_related("actor__user")
                    .order_by("-pk")[:100]
                ],
            ),
            notes=warnings,
            extra={
                "state": r.state,
                "notice": r.notice_id,
                "items": [
                    attrs(x, ("pk", "quantity", "received", "lost", "remaining", "away_id"))
                    for x in rows
                ],
            },
        )

    @command(
        "new",
        "登记调拨或出区|New transfer or exit",
        [
            ref("contract", "原仓协议|Source agreement", c.CONTRACTS),
            code("reference", "指令参考号|Reference", 120),
            ref("move", "已批准监管申请|Supervised movement", MOVES, False),
            ref("target", "调入仓协议|Destination agreement", c.CONTRACTS, False),
            ref("transit", "原仓在途位|Transit bin", c.bins("transit"), False),
            instant("due", "预计转入或返还|Due", False),
            text("carrier", "承运或接收方|Carrier or recipient", 180),
            lines(
                "items",
                "出库明细|Items",
                [ref("position", "原库存行|Source position", c.POSITIONS), qty()],
            ),
            proof(),
        ],
        style="primary",
        create=True,
        help="普通调拨、监管调拨需要目标协议与在途位。暂离只填在途位。直接出区按核准量填写。|Provide destination and transit bin for a transfer. Temporary removals only need a transit bin. Exits follow the authorization.",
    )
    def new(self, r, d):
        return t.create(self, d)

    def checks(self, r):
        return [
            AT,
            text("vehicle", "车辆或交接标识|Vehicle or receipt"),
            lines(
                "scans",
                "逐项实扫|Scans",
                [ITEM, text("source", "来源货位码|Source bin code", 60, scanner=True), SCAN, qty()],
                default=[{"item": x.pk} for x in t.lines(r)],
            ),
            proof(),
        ]

    @command(
        "dispatch",
        "扫码出库|Scan out",
        "checks",
        when=lambda r: r.state == "reserved",
        style="primary",
    )
    def dispatch(self, r, d):
        t.dispatch(self, r, d)

    @command(
        "cancel", "撤销预留|Cancel reservation", [proof()], when=lambda r: r.state == "reserved"
    )
    def cancel(self, r, d):
        t.cancel(self, r, d)

    def intake(self, r):
        lookup = (
            c.bins("receive", "check", warehouse=lambda r: r.target.warehouse)
            if r.target_id
            else c.bins("reserve", "pick", "hold", warehouse=lambda r: r.contract.warehouse)
        )
        return [
            ITEM,
            code("reference", "交接凭据号|Receipt reference", 120),
            AT,
            SCAN,
            ref("bin", "收货位|Receiving bin", lookup),
            text("target", "货位扫码|Scanned bin", 60, scanner=True),
            qty(),
            c.PLATE,
            number("temperature", "实测 °C|Measured °C", -273, 999, 2, required=False),
            flag("damaged", "残损|Damaged"),
            text("variance", "差异记录|Exception", 300, False),
            proof(),
        ]

    @command("receive", "核对转入或返还|Receive or return", "intake", when=away, style="primary")
    def receive(self, r, d):
        return t.receipt(self, r, d)

    @command(
        "short",
        "核准在途损耗|Approve shortfall",
        [
            ITEM,
            AT,
            proof("剩余全部未达数量的处置授权|Disposition for all missing units on this line"),
        ],
        when=lambda r: away(r) and not r.move_id,
        roles=LEADS,
        style="danger",
    )
    def shortage(self, r, d):
        t.shortage(self, r, d)

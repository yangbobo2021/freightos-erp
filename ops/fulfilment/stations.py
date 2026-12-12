# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db.models import F

from ..access import LEADS, OPERATIONS
from ..boards.base import command, group, label, link, stamp, table
from ..boards.forms import Lookup, choice, code, count, day, instant, lines, proof, ref, text
from ..boards.freight import DIRECTIONS, EQUIPMENT, MODES, qty
from ..boards.freight import amount_text as num
from ..models import Role
from ..warehouse import common as c
from . import carton_plan as plan
from . import packing as pack
from . import shipping as ship
from .models import CartonLine
from .waves import Reverse

CASE = code("carton", "箱号实扫|Scan carton", 48)
AT = instant("at", "实际时间|Event time")
SEAL = text("seal", "封识|Seal", 100)
TOTE = text("tote", "原周转箱|Source tote", 80)
SCAN = text("scan", "货物实扫|Scan goods", 250, scanner=True)
TRUCK = text("vehicle", "车次或运载标识|Transport reference", 100)
TRANSFER = [
    CASE,
    SEAL,
    code("source", "来源位实扫|Scan from bin", 60, scanner=True),
    code("target", "目标位实扫|Scan target bin", 60, scanner=True),
    AT,
    proof(),
]
LOAD = [
    CASE,
    SEAL,
    code("source", "待发位实扫|Scan staging bin", 60, scanner=True),
    TRUCK,
    AT,
    proof(),
]
LOADERS = (*c.STORE, Role.DISPATCH)


def line(undo=False):
    def limit(q, req, r):
        q = q.filter(carton=r).select_related("scan__position__lot__product")
        return q.filter(packed__gt=0) if undo else q.filter(packed__lt=F("quantity"))

    return ref(
        "item",
        "计划行|Carton item",
        Lookup(
            CartonLine,
            (
                "scan__position__plate",
                "scan__position__lot__product__sku",
                "scan__position__lot__serial",
            ),
            lambda x: (
                f"{x.pk} · {x.scan.position.plate} · {x.scan.position.lot.product.sku} · {num(x.packed)}/{num(x.quantity)}"
            ),
            limit,
        ),
    )


def history(log):
    data = log.select_related("carton", "actor__user", "event").order_by("-at", "-pk")
    if not data:
        return None
    return table(
        "实绩与复核|Actual handling",
        [
            "时间|Time",
            "操作|Action",
            "箱号|Carton",
            "经办|Operator",
            "标识|Reference",
            "凭据|Evidence",
            "流水|Posting",
        ],
        [
            [
                stamp(x.at),
                label(pack.LABELS[x.action]),
                link(x.carton, plan.CARTONS) if x.carton else "",
                x.actor.user.username,
                x.reference,
                x.evidence,
                link(x.event, c.EVENTS) if x.event else "",
            ]
            for x in data
        ],
    )


def summary(r):
    boxes = list(pack.boxes(r))
    if not boxes:
        return None
    m = ship.measures(boxes)
    return group(
        "交运实绩|Dispatch",
        [
            ("箱数|Cartons", len(boxes)),
            ("实重合计 kg|Measured kg", num(m["weight"])),
            ("外尺寸体积 m³|Outer m³", num(m["volume"])),
            ("已装载|Loaded", sum(1 for b in boxes if b.state in ("sent", "loaded"))),
            ("复核人|Checked by", r.reviewer.user.username if r.reviewer_id else ""),
            ("复核时间|Checked", stamp(r.checked_at)),
            ("复核结论|Check", r.review),
            ("专项复核|Special review", r.special),
            ("运载标识|Transport", r.vehicle),
            ("交接号|Handover", r.handover),
            (
                "出库流水|Stock event",
                link(r.dispatch_event, c.EVENTS) if r.dispatch_event_id else "",
            ),
            ("签收人或单票|Signed by or shipment", r.recipient_signer),
        ],
    )


def document(r, totals, table):
    if not totals or r.state not in ("ready", "sent", "delivered"):
        return []
    header = group(
        "委托指令|Instruction",
        [
            ("货主|Owner", r.contract.owner.name),
            ("仓库|Warehouse", r.contract.warehouse.name),
            ("收货方|Recipient", r.recipient),
            ("送达地址|Address", r.address),
            ("承运人|Carrier", r.carrier),
            ("服务|Service", r.service),
            ("交运时间|Handover time", stamp(r.dispatched_at)),
        ],
    )
    return [
        dict(
            title=["交运核对单", "Dispatch record"],
            code=r.number,
            sections=[header, totals, table],
            footer=["据实签收，异常请注明", "Record discrepancies on receipt"],
        )
    ]


class CaseActions(c.StockBoard):
    @command(
        "fill",
        "扫码装箱|Pack by scan",
        [line(), CASE, TOTE, SCAN, qty(), code("station", "包装位|Packing bin", 60), AT, proof()],
        when=lambda r: (
            r.state in ("open", "filling") and r.items.filter(packed__lt=F("quantity")).exists()
        ),
        style="primary",
    )
    def fill(self, r, d):
        pack.fill(self, r, d)

    @command(
        "seal",
        "称重封箱|Weigh and seal",
        [
            CASE,
            SEAL,
            qty("actual", "实测毛重 kg|Scale kg"),
            text("gap", "称重差异说明|Weight variance", 300, False),
            AT,
            proof(),
        ],
        when=lambda r: (
            r.state == "filling" and not r.items.filter(packed__lt=F("quantity")).exists()
        ),
        style="primary",
    )
    def seal(self, r, d):
        pack.seal(self, r, d)

    @command(
        "open",
        "拆封核对|Open seal",
        [CASE, SEAL, AT, proof()],
        roles=LEADS,
        when=lambda r: r.state == "sealed",
        style="danger",
    )
    def reopen(self, r, d):
        pack.reopen(self, r, d)

    def empty_fields(self, r):
        return [
            CASE,
            AT,
            lines(
                "items",
                "整箱退回|Return all items",
                [
                    line(True),
                    TOTE,
                    SCAN,
                    code("bin", "原包装位|Original pack bin", 60, scanner=True),
                    qty(),
                ],
                hi=500,
                default=[
                    dict(item=x.pk, quantity=num(x.packed)) for x in r.items.filter(packed__gt=0)
                ],
            ),
            proof(),
        ]

    @command(
        "empty",
        "撤装回箱|Unpack",
        "empty_fields",
        roles=LEADS,
        when=lambda r: r.state == "filling",
        style="danger",
    )
    def empty(self, r, d):
        pack.empty(self, r, d)

    @command(
        "stage",
        "整箱集货|Stage carton",
        [
            ref(
                "stage",
                "待发位|Stage bin",
                c.bins("stage", warehouse=lambda x: x.order.contract.warehouse),
            ),
            *TRANSFER,
        ],
        when=lambda r: r.state == "sealed",
        style="primary",
    )
    def stage(self, r, d):
        pack.stage(self, r, d)

    @command(
        "unstage",
        "退回包装位|Return to packing",
        TRANSFER,
        roles=LEADS,
        when=lambda r: r.state == "staged" and r.order.state != "ready",
        style="danger",
    )
    def unstage(self, r, d):
        pack.stage(self, r, d, True)

    @command(
        "load",
        "装载核对|Load",
        LOAD,
        roles=LOADERS,
        when=lambda r: r.state == "staged" and r.order.state == "ready",
        style="primary",
    )
    def load(self, r, d):
        ship.load(self, r, d)

    @command(
        "unload",
        "撤载|Unload",
        LOAD,
        roles=LOADERS,
        when=lambda r: r.state == "loaded",
        style="danger",
    )
    def unload(self, r, d):
        ship.load(self, r, d, True)


class OrderActions(Reverse):
    @command(
        "shipment",
        "按实装创建单票|Create shipment from cartons",
        [
            choice("mode", "运输方式|Mode", MODES),
            choice("direction", "方向|Direction", DIRECTIONS),
            choice("equipment", "运输单元|Equipment", EQUIPMENT),
            count("quantity", "运输单元数|Equipment count", 1, 999, default=1),
            proof(),
        ],
        roles=OPERATIONS,
        when=lambda r: r.state in ("review", "packed") and not r.shipment_id,
    )
    def create_job(self, r, d):
        ship.create_job(self, r, d)

    @command(
        "review",
        "出货复核|Check dispatch",
        [
            choice(
                "decision",
                "复核结果|Review",
                {"approve": "放行|Release", "reject": "退回重检|Reject"},
            ),
            AT,
            text("vehicle", "车次或运载标识|Transport reference", 100, False),
            count("packages", "复核箱数|Checked packages", required=False),
            qty("weight", "实测总重 kg|Total measured kg", required=False),
            text("special", "专项复核记录|Special cargo evidence", 300, False),
            proof(),
        ],
        roles=LEADS,
        when=lambda r: r.state == "review",
        style="primary",
    )
    def check(self, r, d):
        ship.review(self, r, d)

    @command(
        "revoke",
        "撤回出货放行|Revoke release",
        [AT, proof()],
        roles=LEADS,
        when=lambda r: r.state == "ready",
        style="danger",
    )
    def revoke(self, r, d):
        ship.revoke(self, r, d)

    @command(
        "ship",
        "交运出库|Dispatch",
        [TRUCK, text("handover", "承运交接号|Carrier handover"), AT, proof()],
        roles=LOADERS,
        when=lambda r: r.state == "ready",
        style="primary",
    )
    def send(self, r, d):
        ship.dispatch(self, r, d)

    @command(
        "pod",
        "登记签收|Record delivery",
        [
            day("day", "签收日（仓库时区）|Receipt date in warehouse time"),
            text("signer", "签收人|Signed by", 150),
            proof(),
        ],
        roles=(*LOADERS, Role.SERVICE, Role.OPS),
        when=lambda r: r.state == "sent" and not r.shipment_id,
        style="primary",
    )
    def pod(self, r, d):
        ship.deliver(self.req, r, d["day"], d["signer"], d["evidence"])

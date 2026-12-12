# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Operational inventory views backed by the same signed journal as movements."""

import json

from django.core.serializers.json import DjangoJSONEncoder
from django.db.models import Q
from django.utils import timezone

from ..boards.base import (
    BOARDS,
    cell,
    group,
    label,
    link,
    note,
    page,
    register,
    route,
    stamp,
    state,
    table,
)
from ..boards.freight import amount_text as num
from ..entries.validation import attrs
from . import common as c
from . import holds, lineage
from .models import StockEvent, StockLot, StockPosition, StockPosting
from .relocate import MovementCommands

POSCOLS = [
    "库存|Inventory",
    "货位|Bin",
    "货主|Owner",
    "商品|Product",
    "批次|Lot",
    "性质|Condition",
    "数量|Quantity",
    "预留|Reserved",
    "可拣|Pickable",
    "有效至|Expiry",
]
POSTCOLS = [
    "流水|Event",
    "时间|Time",
    "作业|Operation",
    "库存|Inventory",
    "货位|Bin",
    "SKU",
    "数量变化|Delta",
    "占用变化|Commitment",
    "结余|After",
    "占用|Reserved",
    "经办|Operator",
]
LSTATES = {"active": "在库|On hand", "empty": "已清|Empty", "hold": "冻结|Held"}
PSTATES = {"active": "在库|On hand", "empty": "已清|Empty"}
FILTERS = {
    "customer": "lot__contract__owner_id",
    "warehouse": "bin__warehouse_id",
    "contract": "lot__contract_id",
    "product": "lot__product_id",
    "lot": "lot_id",
    "bin": "bin_id",
    "condition": "condition",
    "batch": "lot__batch",
    "plate": "plate",
}
FIELDS = (
    "number",
    "bin__code",
    "bin__warehouse__code",
    "plate",
    "lot__number",
    "lot__batch",
    "lot__contract__owner__name",
    "lot__serial",
    "lot__product__sku",
    "lot__product__name",
    "lot__product__barcode",
)


def pickable(p, at=None):
    return p.available if c.usable(p, at) else 0


def posrow(p):
    lot = p.lot
    return [
        c.stock(p),
        c.at_bin(p.bin),
        c.owner(lot.contract),
        c.product(lot.product),
        c.lot_label(lot),
        c.condition(p),
        num(p.quantity) + " " + lot.product.uom,
        num(p.reserved),
        num(pickable(p)),
        str(lot.expiry or ""),
    ]


def list_positions(q):
    return table("货位库存|Positions", POSCOLS, map(posrow, q))


def posting_row(p):
    return [
        link(p.event, c.EVENTS),
        stamp(p.event.at),
        label(c.KINDS[p.event.kind]),
        c.stock(p.position),
        c.at_bin(p.position.bin),
        p.position.lot.product.sku,
        num(p.quantity),
        num(p.reservation),
        num(p.after),
        num(p.committed),
        p.event.actor.user.username,
    ]


def movements(q):
    return table(
        "库存明细账|Inventory movements",
        POSTCOLS,
        map(
            posting_row,
            q.select_related(
                "position__bin__warehouse", "event__actor__user", "position__lot__product"
            ),
        ),
    )


def statement(r, positions):
    at = timezone.now()
    data = dict(
        schema="portfold.inventory.v1",
        as_of=at.isoformat(),
        warehouse=r.warehouse.code,
        zone=r.warehouse.zone,
        owner=r.owner.number,
        agreement=r.reference,
        positions=[],
    )
    for pos in positions.order_by("lot__product__sku", "lot_id", "bin_id", "id").iterator(
        chunk_size=500
    ):
        lot = pos.lot
        data["positions"].append(
            dict(
                bin=pos.bin.code,
                location=pos.bin.zone,
                usage=pos.bin.usage,
                sku=lot.product.sku,
                name=lot.product.name,
                unit=lot.product.uom,
                lot=lot.number,
                lot_state=lot.state,
                **attrs(lot, ("received", "expiry", "serial", "batch", "manufactured")),
                bond=lot.bond.number if lot.bond_id else None,
                pickable=num(pickable(pos, at)),
                **attrs(
                    pos,
                    (
                        "number",
                        "plate",
                        "condition",
                        "quantity",
                        "reserved",
                        "locked",
                        "version",
                        "last_at",
                    ),
                ),
            )
        )
    return json.dumps(
        data, cls=DjangoJSONEncoder, ensure_ascii=False, indent=2
    ).encode(), "application/json"


def source(board, event):
    resource = BOARDS.get(event.source)
    if resource and board.req.member.role in resource.read:
        return cell(event.reference, route(event.source, event.related))
    return event.reference


def detail(p):
    lot = p.lot
    return group(
        "库存身份|Stock identity",
        [
            ("仓库|Site", c.at_site(p.bin.warehouse)),
            ("位置|Bin", c.at_bin(p.bin)),
            ("容器|Plate", p.plate),
            ("货主|Owner", c.owner(lot.contract)),
            ("协议|Contract", link(lot.contract, c.TERMS)),
            ("商品|Product", c.product(lot.product)),
            ("计量单位|Unit", lot.product.uom),
            ("入库批次|Lot", c.lot_label(lot)),
            ("制造批号|Batch", lot.batch),
            ("序列号|Serial", lot.serial),
            ("效期|Expires", str(lot.expiry or "")),
            ("库存性质|Condition", c.condition(p)),
            ("实物变动|Last physical activity", stamp(p.last_at)),
            ("监管批次|Supervised lot", lot.bond.number if lot.bond_id else ""),
        ],
    )


@register
class Lots(holds.TraceCommands):
    model = StockLot
    slug = c.LOTS
    title = "批号与序列追溯|Lot & serial trace"
    subtitle = "从货主商品定位到收货批次、效期、库位和流转。|Trace each receipt, expiry, slot and subsequent change."
    noun = "批次|Lot"
    columns = [
        "批次|Lot",
        "仓库|Warehouse",
        "货主|Owner",
        "商品|Product",
        "批号|Batch",
        "序列号|Serial",
        "有效至|Expiry",
        "原始数量|Original",
        "在库|On hand",
        "状态|State",
    ]
    filters = {
        "product": "product_id",
        "customer": "contract__owner_id",
        "warehouse": "contract__warehouse_id",
        "contract": "contract_id",
        "bond": "bond_id",
        "batch": "batch",
        "serial": "serial",
    }
    select = ("contract__warehouse", "contract__owner", "product", "bond")
    search = (
        "number",
        "product__sku",
        "product__name",
        "serial",
        "batch",
        "product__barcode",
        "contract__owner__name",
        "bond__reference",
    )
    states = LSTATES

    def row(self, r):
        return [
            c.lot_label(r),
            c.at_site(r.contract.warehouse),
            c.owner(r.contract),
            c.product(r.product),
            r.batch,
            r.serial,
            str(r.expiry or ""),
            num(r.original),
            num(r.on_hand) + " " + r.product.uom,
            state(r.state, self.states),
        ]

    def display(self, r):
        q = r.positions.select_related(*c.ACTIVE).order_by("-quantity", "pk")
        records = StockPosting.objects.filter(position__lot=r).order_by("-pk")
        return page(
            group(
                "追溯|Traceability",
                [
                    ("仓库|Site", c.at_site(r.contract.warehouse)),
                    ("货主|Owner", c.owner(r.contract)),
                    ("商品|Product", c.product(r.product)),
                    ("批号|Batch", r.batch),
                    ("序列|Serial", r.serial),
                    ("生产|Manufactured", str(r.manufactured or "")),
                    ("有效至|Expiry", str(r.expiry or "")),
                    ("实际收货|Received", stamp(r.received)),
                    ("监管批次|Supervised lot", r.bond.number if r.bond_id else ""),
                    ("最近决定|Reason", r.reason),
                ],
            ),
            holds.history(r),
            lineage.trace(r),
            list_positions(q[:100]),
            movements(records[:100]),
            metrics=[
                ("入库|Original", num(r.original) + " " + r.product.uom),
                ("在库|On hand", num(r.on_hand)),
                ("可拣|Pickable", num(sum(pickable(p) for p in q))),
            ],
            extra=attrs(r, ("on_hand", "state", "batch", "serial", "expiry")),
        )


@register
class Inventory(MovementCommands):
    model = StockPosition
    slug = c.STOCK
    title = "即时库存|Inventory"
    subtitle = "区分实物、预留、可拣和隔离，按货主、批次或容器检索。|Search by owner, lot, position, SKU or handling unit."
    noun = "库存|Position"
    states = PSTATES
    columns = POSCOLS
    select = c.ACTIVE
    filters = FILTERS
    search = FIELDS
    order = ("state", "-id")

    def row(self, r):
        return posrow(r)

    def overview(self, q):
        live = q.filter(state="active")
        return page(
            metrics=[
                ("库存行|Positions", live.count()),
                ("有预留|Committed", live.filter(reserved__gt=0).count()),
                (
                    "待检或隔离|Review or hold",
                    live.filter(
                        Q(condition__in=("hold", "qa", "damage", "return"))
                        | Q(locked=True)
                        | Q(lot__state="hold")
                    ).count(),
                ),
                (
                    "不同商品|Distinct SKUs",
                    live.order_by().values("lot__product_id").distinct().count(),
                ),
            ]
        )

    def display(self, r):
        available = pickable(r)
        alerts = []
        if not available and r.quantity:
            alerts.append(
                note(
                    "当前不可拣。请核实品质、效期、监管状态、占用及作业区。|Review restrictions, expiry, reservations and bin use.",
                    "warn",
                )
            )
        return page(
            detail(r),
            movements(r.entries.order_by("-pk")[:100]),
            notes=alerts,
            metrics=[
                ("实物|On hand", num(r.quantity)),
                ("预留|Reserved", num(r.reserved)),
                ("可拣|Pickable", num(available)),
                ("占用 m³|Used m³", num(r.quantity * r.lot.product.volume)),
            ],
            extra={
                **attrs(
                    r,
                    (
                        "condition",
                        "quantity",
                        "reserved",
                        "locked",
                        "state",
                        "plate",
                        "lot_id",
                        "bin_id",
                    ),
                ),
                "pickable": num(available),
            },
        )


@register
class Ledger(c.StockBoard):
    model = StockEvent
    slug = c.EVENTS
    title = "库存流水|Stock journal"
    subtitle = "每笔作业的来源、实际时间、入账时间与逐位变动。|Sources, physical dates, recording times and balances at every bin."
    noun = "流水|Posting"
    columns = [
        "流水|Event",
        "作业|Operation",
        "仓库|Site",
        "货主|Owner",
        "发生时间|Effective",
        "来源|Source",
        "经办|Operator",
    ]
    filters = {
        "warehouse": "warehouse_id",
        "customer": "owner_id",
        "kind": "kind",
        "lot": "entries__position__lot_id",
        "product": "entries__position__lot__product_id",
        "bin": "entries__position__bin_id",
        "position": "entries__position_id",
    }
    search = (
        "number",
        "owner__name",
        "warehouse__code",
        "reference",
        "entries__position__lot__serial",
        "entries__position__lot__product__sku",
        "entries__position__plate",
    )
    select = ("actor__user", "warehouse", "owner")

    def row(self, r):
        return [
            link(r, self.slug),
            label(c.KINDS[r.kind]),
            c.at_site(r.warehouse),
            c.owner(r),
            stamp(r.at),
            source(self, r),
            r.actor.user.username,
        ]

    def display(self, r):
        return page(
            group(
                "作业依据|Occurrence",
                [
                    ("来源|Source", source(self, r)),
                    ("仓库|Warehouse", c.at_site(r.warehouse)),
                    ("货主|Owner", c.owner(r)),
                    ("发生时间|Effective", stamp(r.at)),
                    ("入账时间|Booked", stamp(r.created_at)),
                    ("经办|Operator", r.actor.user.username),
                    ("凭证|Evidence", r.evidence),
                ],
            ),
            movements(r.entries.order_by("pk")[:200]),
            notes=[
                note(
                    "页面显示前 200 行，下载可核对完整明细。|First 200 rows shown. Download the full report for all entries."
                )
            ]
            if r.entries.count() > 200
            else [],
            extra={"kind": r.kind},
        )

    def downloads(self, r):
        return {"entries": ("逐行明细|All postings", r.number + "-postings.json")}

    def download(self, r, key):
        data = dict(
            schema="portfold.postings.v1",
            event=r.number,
            warehouse=r.warehouse.code,
            owner=r.owner.number,
            kind=r.kind,
            source=r.reference,
            at=r.at.isoformat(),
            booked=r.created_at.isoformat(),
            operator=r.actor.user.username,
            entries=[
                dict(
                    position=x.position.number,
                    bin=x.position.bin.code,
                    lot=x.position.lot.number,
                    plate=x.position.plate,
                    sku=x.position.lot.product.sku,
                    uom=x.position.lot.product.uom,
                    **attrs(x, ("quantity", "reservation", "after", "committed")),
                )
                for x in r.entries.select_related(
                    "position__bin", "position__lot__product"
                ).iterator(chunk_size=500)
            ],
        )
        return json.dumps(data, ensure_ascii=False, indent=2).encode(), "application/json"

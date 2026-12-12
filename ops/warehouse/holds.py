# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A recall covers traceable history as well as new matches until a supervisor resolves it."""

from collections import defaultdict

from django.db.models import Q
from django.utils import timezone

from ..access import LEADS, record_event, revise
from ..boards.base import command, group, label, link, page, register, route, stamp, state, table
from ..boards.duties import request_action, resolve_action
from ..boards.forms import choice, code, proof
from ..boards.freight import amount_text as num
from ..boards.freight import ensure
from ..controls.registers import independent
from . import common as c
from .models import RestrictedLot, StockLot, StockPosting, StockRestriction

HOLDS = "stock-holds"
SCOPES = {
    "lot": "本次收货批次|Receipt lot",
    "batch": "同货主同商品同生产批号|All matching batches",
    "product": "同货主全部同品|All units of this product",
}


def matches(lot):
    return StockRestriction.objects.filter(product=lot.product, state="active").filter(
        Q(scope="product") | Q(scope="batch", batch=lot.batch) | Q(scope="lot", origin=lot)
    )


def attach(record, lots):
    affected = [
        RestrictedLot(
            workspace_id=record.workspace_id, restriction=record, lot=x, quantity=x.on_hand
        )
        for x in lots
    ]
    RestrictedLot.objects.bulk_create(affected, batch_size=400)
    for start in range(0, len(lots), 400):
        block = lots[start : start + 400]
        for lot in block:
            if lot.on_hand:
                lot.state = "hold"
                lot.reason = record.reference
                lot.version += 1
                lot.updated_at = timezone.now()
        StockLot.objects.bulk_update(
            [x for x in block if x.on_hand],
            ["state", "reason", "version", "updated_at"],
            batch_size=120,
        )


def screen(lots):
    if not lots:
        return
    q = StockRestriction.objects.filter(
        workspace_id=lots[0].workspace_id, state="active", scope__in=("product", "batch")
    )
    linked = defaultdict(list)
    for r in q:
        linked[r.product_id].append(r)
    if not linked:
        return
    changes = defaultdict(list)
    for x in lots:
        for r in linked[x.product_id]:
            if r.scope == "product" or r.batch == x.batch:
                changes[r].append(x)
    for r, items in changes.items():
        attach(r, items)
        revise(r)


def apply(board, lot, d):
    board.face_products = {lot.product_id}
    scope = d["scope"]
    related = StockLot.objects.filter(product=lot.product)
    if scope == "batch":
        ensure(lot.batch, "该批次没有生产批号，请选择按入库批次或商品冻结。")
        related = related.filter(batch=lot.batch)
    elif scope == "lot":
        related = related.filter(pk=lot.pk)
    record = board.add(
        StockRestriction,
        "HLD",
        origin=lot,
        author=board.req.member,
        started=timezone.now(),
        product=lot.product,
        batch=lot.batch,
        state="active",
        **d,
    )
    from .lineage import descendants

    lots = list(descendants(board.ws, related.values_list("pk", flat=True)))
    board.face_products.update(x.product_id for x in lots)
    attach(record, lots)
    request_action(
        board.req, route(HOLDS, record.pk), "recall", record.number + " · 核实冻结范围与去向"
    )
    record_event(board.req, record, "recall", lot=lot.number, scope=scope)
    return HOLDS, record


class TraceCommands(c.StockBoard):
    @command(
        "hold",
        "冻结或召回|Hold or recall",
        [
            code("reference", "冻结单号|Reference", 120),
            choice("scope", "范围|Scope", SCOPES),
            proof("风险来源和处置依据|Basis for hold"),
        ],
        style="danger",
    )
    def hold(self, r, d):
        return apply(self, r, d)


def history(lot):
    q = lot.restrictions_applied.select_related("restriction").order_by("-pk")[:50]
    return (
        table(
            "冻结与召回|Holds and recalls",
            ["单号|Notice", "范围|Scope", "冻结时库存|On hand at hold", "状态|Status"],
            [
                (
                    link(x.restriction, HOLDS),
                    label(SCOPES[x.restriction.scope]),
                    num(x.quantity),
                    state(x.restriction.state, Restrictions.states),
                )
                for x in q
            ],
        )
        if q
        else None
    )


@register
class Restrictions(c.StockBoard):
    model = StockRestriction
    slug = HOLDS
    title = "库存冻结与召回|Stock holds & recalls"
    subtitle = "按单批、制造批号或货主商品追踪历史流转和当前影响。|Trace historical and current exposure by lot, batch or owner product."
    noun = "冻结单|Hold"
    columns = [
        "单号|Notice",
        "货主|Owner",
        "商品|Product",
        "范围|Scope",
        "通知号|Reference",
        "冻结时间|Started",
        "状态|State",
    ]
    states = {"active": "冻结中|On hold", "cleared": "已解除|Cleared"}
    search = (
        "number",
        "reference",
        "product__sku",
        "product__owner__name",
        "batch",
        "origin__number",
    )
    select = ("author__user", "reviewer__user", "origin", "product__owner")
    filters = {
        "customer": "product__owner_id",
        "product": "product_id",
        "lot": "affected__lot_id",
        "warehouse": "affected__lot__contract__warehouse_id",
    }

    def row(self, r):
        return [
            link(r, HOLDS),
            c.owner(r.product),
            c.product(r.product),
            label(SCOPES[r.scope]),
            r.reference,
            stamp(r.started),
            state(r.state, self.states),
        ]

    def departures(self, r):
        return (
            StockPosting.objects.filter(
                position__lot__restrictions_applied__restriction=r,
                quantity__lt=0,
                event__kind__in=(
                    "ship",
                    "dispose",
                    "transfer",
                    "arrive",
                    "service",
                    "assemble",
                    "split",
                    "bond-exit",
                    "hub-out",
                ),
            )
            .select_related("event__warehouse", "position__lot")
            .order_by("-pk")
        )

    def display(self, r):
        stock = StockLot.objects.filter(restrictions_applied__restriction=r).select_related(
            "contract__warehouse", "product"
        )
        shipped = self.departures(r)
        return page(
            group(
                "影响范围|Scope",
                [
                    ("来源|Origin lot", c.lot_label(r.origin)),
                    ("货主|Owner", c.owner(r.product)),
                    ("商品|Product", c.product(r.product)),
                    ("批号|Batch", r.batch),
                    ("范围|Scope", label(SCOPES[r.scope])),
                    ("通知|Reference", r.reference),
                    ("发起人|Issued by", r.author.user.username),
                    ("冻结依据|Evidence", r.evidence),
                    ("解冻人|Released by", r.reviewer.user.username if r.reviewer_id else ""),
                    ("解冻|Released", stamp(r.closed)),
                    ("决定|Decision", r.decision),
                ],
            ),
            table(
                "受影响批次|Affected lots",
                [
                    "批次|Lot",
                    "商品|SKU",
                    "仓库|Site",
                    "生产批号|Batch",
                    "序列|Serial",
                    "在库|On hand",
                    "收货|Received",
                ],
                [
                    (
                        c.lot_label(x),
                        x.product.sku,
                        c.at_site(x.contract.warehouse),
                        x.batch,
                        x.serial,
                        num(x.on_hand),
                        stamp(x.received),
                    )
                    for x in stock.order_by("-pk")[:150]
                ],
            ),
            table(
                "去向与加工|Outward and processing history",
                ["流水|Event", "作业|Kind", "时间|Time", "批次|Lot", "数量|Units"],
                [
                    (
                        link(x.event, c.EVENTS),
                        label(c.KINDS[x.event.kind]),
                        stamp(x.event.at),
                        c.lot_label(x.position.lot),
                        num(-x.quantity),
                    )
                    for x in shipped[:100]
                ],
            ),
            metrics=[
                ("关联批次|Lots", stock.count()),
                ("仍有存量|Positive lots", stock.filter(on_hand__gt=0).count()),
                ("去向|Outward movements", shipped.count()),
            ],
            extra={"affected": stock.count(), "outward": shipped.count(), "state": r.state},
        )

    def downloads(self, r):
        return {"trace": ("全部受影响批次与流水|Download trace", r.number + "-lots.json")}

    def download(self, r, key):
        import json

        lots = r.affected.select_related("lot__contract__warehouse", "lot__product")
        return json.dumps(
            dict(
                reference=r.reference,
                sku=r.product.sku,
                owner=r.product.owner.number,
                lots=[
                    dict(
                        lot=x.lot.number,
                        sku=x.lot.product.sku,
                        warehouse=x.lot.contract.warehouse.code,
                        batch=x.lot.batch,
                        serial=x.lot.serial,
                        on_hold=num(x.quantity),
                        remaining=num(x.lot.on_hand),
                    )
                    for x in lots.iterator(chunk_size=300)
                ],
                history=[
                    dict(
                        event=x.event.number,
                        kind=x.event.kind,
                        reference=x.event.reference,
                        at=x.event.at.isoformat(),
                        lot=x.position.lot.number,
                        quantity=num(-x.quantity),
                    )
                    for x in self.departures(r).iterator(chunk_size=300)
                ],
            ),
            ensure_ascii=False,
            indent=2,
        ).encode(), "application/json"

    @command(
        "clear",
        "核实解冻|Resolve hold",
        [proof("处置结果、下游核实与解冻依据|Outcome, follow-up and release authority")],
        roles=LEADS,
        when=lambda r: r.state == "active",
        style="primary",
    )
    def clear(self, r, d):
        independent(self, r)
        self.face_products = set(r.affected.values_list("lot__product_id", flat=True))
        revise(
            r,
            state="cleared",
            reviewer=self.req.member,
            decision=d["evidence"],
            closed=timezone.now(),
        )
        from django.db.models import F

        linked = StockLot.objects.filter(restrictions_applied__restriction=r, state="hold").exclude(
            restrictions_applied__restriction__state="active"
        )
        linked.update(
            state="active",
            version=F("version") + 1,
            updated_at=timezone.now(),
            reason=d["evidence"],
        )
        resolve_action(self.req, route(HOLDS, r.pk), "recall", d["evidence"])

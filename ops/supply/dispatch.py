# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal

from django.utils import timezone

from ..access import DESK, OPERATIONS, record_event, revise
from ..boards.base import (
    Board,
    command,
    external,
    group,
    link,
    note,
    page,
    register,
    stamp,
    state,
    table,
)
from ..boards.forms import choice, count, instant, lines, number, pair, proof, text
from ..boards.freight import amount_text as value
from ..boards.freight import ensure, lane, qty
from ..models import CargoLine, Role, Stage
from ..movement import REVIEWED
from ..records import ensure_open
from .attention import changed_order
from .catalog import check_units
from .models import Dispatch
from .planning import freight
from .service import ensure_ready, refresh


def allocations(batch):
    return batch.items.select_related("line__order", "line__product").order_by("id")


def orders(batch):
    return {row.line.order_id: row.line.order for row in allocations(batch)}.values()


def against(order, entry):
    product = entry.line.product
    return f"{order.number} · {entry.line.line} · {product.sku} · {value(entry.quantity)} {product.uom}"


def cargo_data(product, entry, row):
    return dict(
        goods=product.name,
        category=product.category,
        sku=product.sku,
        hs_code=product.hs_code,
        country=product.country,
        packages=row["packages"],
        package_type=product.package,
        weight=row["weight"],
        volume=row["volume"],
        lot=row["lot"],
        temp_min=product.temperature_min,
        temp_max=product.temperature_max,
        clearance_ref=row["clearance"],
        notes=f"{entry.line.order.number} / {entry.line.line} · {value(row['actual'])} {product.uom} · {row['reference']}",
    )


def verify_handover(line, actual, at):
    """Reconstruct the balance at every load, including out-of-order receipts."""
    if not actual:
        return
    handovers = line.events.filter(phase="handed").values_list("at", "quantity")
    loads = line.allocations.filter(dispatch__state__in=["loaded", "delivered"]).values_list(
        "dispatch__loaded", "actual"
    )
    events = [
        *((time, 0, q) for time, q in handovers),
        *((time, 1, -q) for time, q in loads),
        (at, 1, -actual),
    ]
    free = Decimal(0)
    for _, _, quantity in sorted(events):
        free += quantity
        ensure(free >= 0, "按交接时间核算，实装数量超过当时的工厂交接量。")


def update_orders(req, batch):
    for order in orders(batch):
        refresh(order)
        if batch.state == "delivered":
            changed_order(req, order)
        record_event(req, order, "dispatch_status", batch=batch.number, progress=batch.state)


def on_milestone(req, job, target, evidence):
    if target not in (Stage.DELIVERED, Stage.CANCELLED):
        return
    current = job.order_batches.exclude(state="void").first()
    if current:
        revise(
            current, state="delivered" if target == Stage.DELIVERED else "void", closure=evidence
        )
        record_event(req, current, "shipment_status", stage=target, evidence=evidence)
        update_orders(req, current)


def guard_step(job, target, day):
    current = job.order_batches.exclude(state="void").first()
    if not current:
        return
    if target == Stage.CANCELLED:
        ensure(current.state == "reserved", "已核对实装的货物不能直接取消。")
    if target in (Stage.LOADED, Stage.DEPARTED, Stage.DELIVERED):
        ensure(current.state == "loaded", "请先在订单发运批次逐行核对实装。")
        ensure(not day or timezone.localdate(current.loaded) <= day, "节点日期早于实际装载。")


def guard_job(job, attrs):
    if job and job.order_batches.exclude(state="void").exists():
        for key in (
            "customer",
            "origin",
            "destination",
            "mode",
            "direction",
            "category",
            "equipment",
            "quantity",
            "goods",
            "weight",
            "volume",
            "packages",
            "incoterm",
        ):
            ensure(
                key not in attrs or attrs[key] == getattr(job, key),
                "已关联发运批次，货量及业务资料请按订单核对。",
            )


@register
class Dispatches(Board):
    module = "supply"
    slug = "dispatches"
    title = "订单发运|Order dispatches"
    noun = "发运批次|Dispatch"
    subtitle = "逐行核对分配、实装差异与交付|Reconcile planned, loaded and delivered amounts"
    model = Dispatch
    select = ("shipment", "owner")
    write = (*OPERATIONS, Role.WAREHOUSE, Role.DISPATCH)
    states = {
        "reserved": "待实装|Allocated",
        "loaded": "已实装|Loaded",
        "delivered": "已交付|Delivered",
        "void": "已释放|Released",
    }
    search = (
        "number",
        "owner__name",
        "shipment__number",
        "items__line__order__reference",
        "items__line__product__sku",
        "items__line__order__number",
    )
    filters = {
        "customer": "owner_id",
        "shipment": "shipment_id",
        "order": "items__line__order_id",
        "owner": "owner_id",
    }
    columns = (
        "发运批次|Dispatch",
        "货主|Owner",
        "单票|Shipment",
        "线路|Lane",
        "最早交期|Earliest due",
        "状态|Status",
    )

    def row(self, r):
        return [
            link(r, self.slug),
            r.owner.name,
            external(r.shipment, "shipments"),
            lane(r.shipment),
            r.deadline,
            state(r.state, self.states),
        ]

    def display(self, r):
        job = r.shipment
        parts = list(allocations(r))
        sheet = table(
            "发运明细|Dispatch lines",
            [
                "订单|Order",
                "版本|Rev",
                "行|Line",
                "SKU",
                "计划|Planned",
                "实装|Actual",
                "包装件数|Packages",
                "毛重 kg|Gross kg",
                "体积 m³|Cube",
                "实装凭据|Reference",
            ],
            [
                [
                    link(p.line.order, "orders"),
                    p.revision,
                    p.line.line,
                    link(p.line.product, "products", "sku"),
                    value(p.quantity),
                    value(p.actual),
                    p.packages,
                    value(p.weight),
                    value(p.volume),
                    p.reference,
                ]
                for p in parts
            ],
        )
        heading = group(
            "单票|Shipment",
            [
                ("业务单|Job", external(job, "shipments")),
                ("货主|Owner", external(r.owner, "customers", "name")),
                ("线路|Lane", lane(job)),
                ("要求交付|Commitment", r.deadline),
                ("装载单元|Equipment", f"{job.quantity} × {job.equipment}"),
                ("发运授权|Authority", r.evidence),
                ("实装时间|Loaded", stamp(r.loaded)),
                ("实装记录|Receipt", r.loading_record),
                ("处理凭据|Closure", r.closure),
            ],
        )
        return page(
            heading,
            sheet,
            notes=[note([r.variance, r.variance], "warning")] if r.variance else [],
            metrics=[
                ("订单行|Lines", len(parts)),
                ("包装件数|Packages", job.packages),
                ("毛重 kg|Gross kg", str(job.weight)),
                ("体积 m³|Volume", str(job.volume)),
            ],
            prints=[
                {
                    "code": r.number,
                    "title": pair("发运核对件|Dispatch reconciliation"),
                    "sections": [heading, sheet],
                    "footer": pair(self.states[r.state]),
                }
            ],
            extra={
                "job": job.pk,
                "state": r.state,
                "items": [
                    {
                        "id": i.pk,
                        "line": i.line_id,
                        "quantity": value(i.quantity),
                        "actual": value(i.actual),
                    }
                    for i in parts
                ],
            },
        )

    def load_fields(self, r):
        choices = {}
        defaults = []
        for entry in allocations(r):
            p = entry.line.product
            w, v, n = freight(p, entry.quantity)
            choices[entry.pk] = against(entry.line.order, entry)
            defaults.append(
                dict(
                    entry=str(entry.pk),
                    actual=value(entry.quantity),
                    packages=n,
                    weight=value(w),
                    volume=value(v),
                )
            )
        return [
            instant("at", "实装时间|Loading time"),
            lines(
                "items",
                "实装明细|Actuals",
                [
                    choice("entry", "订单行与待发量|Planned line", choices),
                    qty("actual", "实装数量|Actual units", 0),
                    count("packages", "实装包装件数|Packages", 0),
                    number("weight", "实际毛重 kg|Gross kg", 0),
                    number("volume", "实际体积 m³|Volume m³", 0),
                    text("lot", "批号|Lot", 80, False),
                    text("reference", "工厂批次或追溯记录|Lot or trace receipt", 160, False),
                    text("clearance", "特殊货物复核凭证|Special cargo review", 180, False),
                ],
                default=defaults,
                hint="默认按商品计量估算。请按真实装载记录逐项核对，未发货行数量及件重填零。|Estimates use product master data. Verify each against loading records. Zero out skipped lines.",
            ),
            text("variance", "差异处理说明|Variance explanation", 300, False),
            proof("实装总凭证|Loading receipt"),
        ]

    @command(
        "load",
        "核对实装|Confirm loading",
        "load_fields",
        when=lambda r: r.state == "reserved",
        style="primary",
    )
    def load(self, r, d):
        job = r.shipment
        from ..rail.guards import uncommitted
        from ..river.guards import uncommitted as river_free

        uncommitted(job)
        river_free(job)
        ensure_open(job)
        ensure(job.stage in (Stage.DRAFT, Stage.BOOKED), "请在进入运输节点前核对。")
        ensure(d["at"] <= timezone.now(), "实装时刻尚未到达。")
        pending = {str(a.pk): a for a in allocations(r)}
        gross = volume = Decimal(0)
        pieces = 0
        changed = False
        for row in d["items"]:
            p = pending.pop(row["entry"], None)
            ensure(p, "同一订单行不可重复核对。")
            line = p.line
            ensure_ready(line.order)
            product = line.product
            actual = row["actual"]
            check_units(product, actual)
            ensure(actual <= p.quantity, "实装数量超过分配。")
            verify_handover(line, actual, d["at"])
            if actual:
                ensure(
                    row["weight"] and row["packages"] and row["volume"],
                    "实际发出时需填写件重体积。",
                )
                if product.category in REVIEWED:
                    ensure(row["clearance"], "请补充特殊货物的人工复核凭证。")
                if product.tracking in ("lot", "expiry"):
                    ensure(row["lot"], "请提供货物批号。")
                if product.tracking == "serial":
                    ensure(row["reference"], "请提供关联序列号记录。")
                cargo = self.add(CargoLine, shipment=job, **cargo_data(product, p, row))
                record_event(
                    self.req, cargo, "order_loading", job.number, line=line.line, batch=r.number
                )
                gross += row["weight"]
                volume += row["volume"]
                pieces += row["packages"]
            else:
                ensure(
                    not any(row[k] for k in ("packages", "weight", "volume")),
                    "未发货的行请将件重体积填零。",
                )
            if actual != p.quantity or (row["weight"], row["volume"], row["packages"]) != freight(
                product, p.quantity
            ):
                changed = True
            revise(
                p, **{k: row[k] for k in ("actual", "weight", "volume", "packages", "reference")}
            )
        ensure(not pending, "请核对所有分配行。")
        ensure(not changed or d["variance"], "请说明计划与实装差异。")
        ensure(0 < pieces < 2**31 and gross < 10**10 and volume < 10**8, "请核对实装合计。")
        revise(
            r, state="loaded", loading_record=d["evidence"], variance=d["variance"], loaded=d["at"]
        )
        from ..contracts.space import protect

        protect(job, dict(weight=gross, volume=volume))
        from ..hubs.common import protect as hubs_protect

        hubs_protect(job, dict(packages=pieces, weight=gross, volume=volume))
        revise(job, packages=pieces, weight=gross, volume=volume)
        from ..sea.guards import on_loading

        on_loading(self.req, job)
        record_event(
            self.req,
            job,
            "load_reconciled",
            batch=r.number,
            packages=pieces,
            weight=gross,
            volume=volume,
            variance=d["variance"],
        )
        update_orders(self.req, r)

    @command(
        "void",
        "释放分配|Release quantities",
        [proof("取消依据|Reason")],
        roles=DESK,
        when=lambda r: r.state == "reserved",
        style="danger",
    )
    def void(self, r, d):
        ensure(not r.auto_created, "自动创建的单票请在单票中取消，系统将同时释放分配。")
        ensure_open(r.shipment)
        revise(r, state="void", closure=d["evidence"])
        update_orders(self.req, r)

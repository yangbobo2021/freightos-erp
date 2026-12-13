# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Allocate by ready balance, delivery commitment and business compatibility."""

from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

from django.utils import timezone

from ..access import Conflict, record_event, revise
from ..boards.base import command, link, note, option, register, suggestions, table
from ..boards.forms import Lookup, choice, count, day, flag, lines, number, proof, ref, text
from ..boards.freight import (
    CATEGORIES,
    DIRECTIONS,
    EQUIPMENT,
    MODES,
    digest,
    ensure,
    qty,
    rounded,
)
from ..boards.freight import amount_text as display
from ..models import Shipment, Stage
from ..movement import UNITS, Direction
from ..workflow import trigger
from .catalog import check_units
from .models import Allocation, Dispatch, OrderLine
from .orders import OrderBoard, active
from .service import available, ensure_ready, refresh


def compatible(q, req, r):
    same = {
        k: getattr(r, k) for k in ("owner", "buyer", "seller", "origin", "destination", "incoterm")
    }
    return (
        q.filter(
            **{"order__" + k: v for k, v in same.items()},
            state="active",
            product__state="active",
            order__state__in=("confirmed", "part"),
            ready__gt=0,
        )
        .exclude(order__revisions__state="pending")
        .select_related("product", "order")
    )


def current_jobs(q, req, r):
    return (
        q.filter(
            customer=r.owner,
            origin=r.origin,
            destination=r.destination,
            stage__in=[Stage.DRAFT, Stage.BOOKED],
        )
        .exclude(order_batches__state__in=["reserved", "loaded", "delivered"])
        .exclude(airhouses__file__state="open")
        .exclude(sea_parts__active=True)
    )


LINE = Lookup(
    OrderLine,
    ("product__sku", "product__name", "line", "order__number", "order__reference"),
    lambda line: (
        f"{line.order.number} · {line.line} · {line.product.sku} · {display(available(line))} {line.product.uom}"
    ),
    compatible,
)
DRAFT = Lookup(
    Shipment,
    ("number", "reference", "booking", "hbl", "customer_name"),
    lambda j: f"{j.number} · {j.reference} · {j.equipment}",
    current_jobs,
)
TRANSPORT = [
    choice("mode", "主运输方式|Main mode", MODES, default="ocean"),
    choice("direction", "业务方向|Direction", DIRECTIONS, default="export"),
    choice("equipment", "装载单元|Equipment", EQUIPMENT, default="40HQ"),
    count("units", "装载单元数|Equipment count", 1, 999, default=1),
]
LIMITS = [
    number("max_weight", "本次货量上限 kg|Weight budget kg"),
    number("max_volume", "本次体积上限 m³|Volume budget m³"),
    day("planned", "计划备货日|Ready date"),
]


def validate_terms(order, d):
    ensure(d["equipment"] in UNITS[d["mode"]], "装载单元不适用所选运输方式。")
    ensure(d["planned"] >= order.placed, "备货日不能早于下单日。")
    ensure(
        d["direction"] != Direction.DOMESTIC or order.origin[:2] == order.destination[:2],
        "境内运输不能跨国家或地区。",
    )
    ensure(d["max_volume"] < 10**8, "请核对体积上限。")


def totals(entries):
    weight = volume = Decimal(0)
    packages = 0
    for line, units in entries:
        w, v, n = freight(line.product, units)
        weight += w
        volume += v
        packages += n
    return weight, volume, packages


def freight(product, units):
    return (
        max(Decimal("0.001"), rounded(units * product.weight)),
        max(Decimal("0.001"), rounded(units * product.volume)),
        int((units / product.multiple).to_integral_value(rounding=ROUND_CEILING)),
    )


def revision(entries):
    return digest(
        sorted(
            (
                line.pk,
                line.version,
                line.order.version,
                line.product.version,
                display(available(line)),
            )
            for line, _ in entries
        )
    )


def ticket(entries, d):
    w, v, n = totals(entries)
    ensure(
        w <= d["max_weight"] and v <= d["max_volume"] and n < 2**31,
        "计划货量超出本次件重或体积限制。",
    )
    return {"weight": w, "volume": v, "packages": n}


def proposals(board, r, d):
    validate_terms(r, d)
    goods = (
        compatible(OrderLine.objects.filter(workspace=board.ws), board.req, r)
        .prefetch_related("allocations__dispatch", "demands__order")
        .order_by("order__due", "order_id", "id")
    )
    if not d["merge"]:
        goods = goods.filter(order=r)
    pool = list(goods[:1001])
    ensure(len(pool) <= 1000, "可用订单行过多，请先关闭合并匹配。")
    candidates = [
        (i, available(i)) for i in pool if i.order.placed <= d["planned"] and available(i)
    ]
    groups = dict.fromkeys(i.product.category for i, q in candidates if i.order_id == r.pk)
    options = []
    for category in groups:
        selected = []
        gross, cube = d["max_weight"], d["max_volume"]
        for line, units in sorted(
            candidates, key=lambda pair: (pair[0].order_id != r.pk, pair[0].order.due, pair[0].pk)
        ):
            p = line.product
            if p.category != category or gross <= 0 or cube <= 0:
                continue
            quantum = (
                p.multiple
                if d["full"]
                else (Decimal(1) if p.tracking == "serial" else Decimal(".001"))
            )
            allowed = min(units, gross / p.weight, cube / p.volume)
            use = (allowed / quantum).to_integral_value(rounding=ROUND_FLOOR) * quantum
            if not use:
                continue
            w, v, n = freight(p, use)
            gross -= w
            cube -= v
            selected.append((line, use))
            if len(selected) >= 100:
                break
        if not any(line.order_id == r.pk for line, q in selected):
            continue
        calc = ticket(selected, d)
        out = {
            k: d[k]
            for k in (
                "max_weight",
                "max_volume",
                "planned",
                "mode",
                "direction",
                "equipment",
                "units",
            )
        }
        out.update(
            snapshot=revision(selected),
            items=[{"item": line.pk, "quantity": display(u)} for line, u in selected],
        )
        deadline = min(line.order.due for line, q in selected)
        sheet = table(
            "订单分配建议|Suggested allocation",
            ("订单|Order", "行|Line", "SKU", "已备可用|Available", "本次|Selected", "约定交付|Due"),
            [
                [
                    link(i.order, "orders"),
                    i.line,
                    i.product.sku,
                    display(available(i)),
                    display(use),
                    i.order.due,
                ]
                for i, use in selected
            ],
        )
        title = CATEGORIES[category].split("|")
        if d["planned"] > deadline:
            title = [title[0] + " · 已超过交期", title[1] + " · Past due"]
        used = (
            f"{display(calc['weight'])} kg · {display(calc['volume'])} m³ · {calc['packages']} pcs"
        )
        options.append(
            option(
                title,
                f"{used} · 余量 {display(gross)} kg / {display(cube)} m³|{used} · Free {display(gross)} kg / {display(cube)} m³",
                out,
                [sheet],
                f"最早交期 {deadline}|Due {deadline}",
            )
        )
    return suggestions(
        "dispatch",
        options,
        "优先本单，其次按交期选择同客户、供应方、线路、货类及条款的其他备妥行。分货类独立核算。|Prioritize this order, then earliest due compatible ready lines. Each category is planned separately.",
        []
        if options
        else [
            note(
                "无符合条件的备妥余量。请检查生产进度、包装倍数和上限。|No eligible quantities. Check progress, pack size and limits.",
                "warning",
            )
        ],
    )


def reserve(board, r, d):
    validate_terms(r, d)
    entries = [(e["item"], e["quantity"]) for e in d["items"]]
    if d["snapshot"] and d["snapshot"] != revision(entries):
        raise Conflict("订单、备妥量或商品资料已更新，请重新规划。")
    ensure(len(set(line.pk for line, q in entries)) == len(entries), "请合并同一订单行。")
    ensure(any(line.order_id == r.pk for line, q in entries), "请至少选择一行当前订单。")
    categories = {line.product.category for line, q in entries}
    ensure(len(categories) == 1, "不同货类请分别发运。")
    category = categories.pop()
    parties = {}
    for line, q in entries:
        ensure_ready(line.order)
        ensure(q <= available(line), f"{line.order.number} · {line.line} 数量大于可分配余量。")
        check_units(line.product, q)
        parties[line.order_id] = line.order
    due = min(o.due for o in parties.values())
    ensure(d["planned"] <= due or d["delay"], "备货日晚于交期，请说明情况。")
    info = ticket(entries, d)
    job = d["shipment"]
    if job:
        from ..rail.guards import uncommitted
        from ..river.guards import uncommitted as river_free

        uncommitted(job)
        river_free(job)
        ensure(not job.releases.exclude(state="void").exists(), "单票已有仓库出货指令。")
        for key in ("mode", "direction", "equipment"):
            ensure(getattr(job, key) == d[key], "现有单票与所选运输方式、方向或装载单元不一致。")
        ensure(
            job.category == category and job.quantity == d["units"],
            "现有单票的货类或装载单元数量不符。",
        )
        ensure(not job.incoterm or job.incoterm == r.incoterm, "贸易条款不符。")
        ensure(
            not job.cargo_lines.filter(void_reason="").exists(),
            "请使用未登记货物明细的单票，避免重复。",
        )
        ensure(
            all(not getattr(job, k) or getattr(job, k) == v for k, v in info.items()),
            "单票已有货量与分配合计不符。",
        )
        from ..contracts.space import protect

        protect(job, {**info, "ready_on": d["planned"]})
        from ..hubs.common import protect as hubs_protect

        hubs_protect(job, {**info, "ready_on": d["planned"]})
        revise(job, ready_on=d["planned"], **info)
    else:
        names = ", ".join(dict.fromkeys(line.product.name for line, q in entries))
        job = board.add(
            Shipment,
            "S",
            customer=r.owner,
            customer_name=r.owner.name,
            owner=board.req.member,
            origin=r.origin,
            destination=r.destination,
            incoterm=r.incoterm,
            mode=d["mode"],
            direction=d["direction"],
            equipment=d["equipment"],
            category=category,
            shipper=r.seller.name,
            consignee=r.buyer.name,
            quantity=d["units"],
            goods=names[:200],
            ready_on=d["planned"],
            reference=r.reference[:120],
            **info,
        )
        trigger(board.req, job, timezone.localdate())
    batch = board.add(
        Dispatch,
        "DP",
        shipment=job,
        owner=r.owner,
        evidence=d["evidence"],
        deadline=due,
        auto_created=d["shipment"] is None,
    )
    for line, q in entries:
        board.add(Allocation, dispatch=batch, line=line, revision=line.order.revision, quantity=q)
    for order in parties.values():
        refresh(order)
        record_event(
            board.req, order, "allocate", batch=batch.number, job=job.number, delay=d["delay"]
        )
    record_event(
        board.req,
        job,
        "order_dispatch",
        batch=batch.number,
        orders=[o.number for o in parties.values()],
        data=info,
    )
    return "dispatches", batch


@register
class Orders(OrderBoard):
    @command(
        "plan",
        "规划发运|Plan dispatch",
        [
            *TRANSPORT,
            *LIMITS,
            flag("merge", "考虑同条件订单|Consider compatible orders", True),
            flag("full", "按整包装优先分配|Whole packs only", True),
        ],
        when=active,
        preview=True,
        style="ai",
    )
    def plan(self, r, d):
        return proposals(self, r, d)

    @command(
        "dispatch",
        "分配发运|Allocate freight",
        [
            *TRANSPORT,
            *LIMITS,
            ref(
                "shipment",
                "使用已有单票，留空建新票|Use a shipment or leave blank to create",
                DRAFT,
                False,
            ),
            lines(
                "items", "发运明细|Allocations", [ref("item", "待发订单行|Ready line", LINE), qty()]
            ),
            text("delay", "超交期说明|Late dispatch reason", 300, False),
            proof("发运授权|Dispatch authority"),
            text("snapshot", "提案版本|Proposal version", 64, False, readonly=True),
        ],
        when=active,
        style="primary",
    )
    def allocate(self, r, d):
        return reserve(self, r, d)

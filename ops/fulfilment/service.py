# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A sales line has a single commitment balance across factory and warehouse paths."""

from django.utils import timezone

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..models import Stage
from ..supply import service as orders
from ..supply.attention import changed_order
from ..supply.catalog import check_units
from ..warehouse import common as c
from ..warehouse import ledger
from .models import Demand, Fulfilment, StockClaim

OUT = "outbound"
RESERVABLE = ("open", "partial")
PRE_PICK = (*RESERVABLE, "reserved")
TERMINAL = ("sent", "delivered", "void")
KINDS = {
    "standard": "标准出货|Standard",
    "retail": "门店配送|Retail delivery",
    "online": "电商小包|E-commerce",
    "return": "退供应方|Return to supplier",
    "replacement": "退货补发|Replacement",
    "sample": "样品|Sample",
}
STATUS = {
    "open": "待分配|Open",
    "partial": "待补配|Short",
    "reserved": "已分配|Reserved",
    "waved": "拣选中|Picking",
    "picked": "已拣齐|Picked",
    "packing": "包装中|Packing",
    "packed": "待集货|Packed",
    "review": "待复核|Review",
    "ready": "待交运|Ready",
    "sent": "已出库|Dispatched",
    "delivered": "已交付|Delivered",
    "void": "已撤销|Voided",
}
RULES = ("batch", "serial", "min_days", "zone", "cases", "single")
COPY = (
    "exchange_for",
    "contract",
    "sale",
    "channel",
    "kind",
    "priority",
    "recipient",
    "destination",
    "address",
    "carrier",
    "service",
    "release_after",
    "due",
)
TASKS = {
    "open": "分配库存",
    "partial": "核对缺货及补配",
    "reserved": "安排拣选",
    "picked": "安排包装",
    "packing": "核对包装",
    "packed": "安排集货",
    "review": "独立出货复核",
    "ready": "登记交运",
    "sent": "收取签收凭据",
}


def tasks(req, r):
    path = route(OUT, r.pk)
    resolve_action(req, path, "warehouse-out", r.state)
    if r.state in TASKS and not (r.shipment_id and r.state == "sent"):
        request_action(
            req,
            path,
            "warehouse-out",
            r.number + " · " + TASKS[r.state],
            shipment=r.shipment,
            due=c.today(r.contract.warehouse, r.due),
            urgent=r.priority == 1 or r.state == "partial" or r.due <= timezone.now(),
        )


def demands(r):
    return r.items.select_related("product", "sale_line").order_by("pk")


def claims(r):
    return (
        StockClaim.objects.filter(demand__order=r)
        .select_related("demand__product", *("position__" + key for key in c.ACTIVE))
        .order_by("pk")
    )


def guard_job(job, attrs):
    if job and any(
        k in attrs and attrs[k] != getattr(job, k)
        for k in ("weight", "volume", "packages", "goods")
    ):
        ensure(
            not job.releases.filter(state__in=("ready", "sent", "delivered")).exists(),
            "仓库已完成放行，不能直接改动货量。",
        )
    if job and any(
        k in attrs and attrs[k] != getattr(job, k)
        for k in ("customer", "origin", "destination", "mode", "direction", "category")
    ):
        ensure(
            not job.releases.exclude(state="void").exists(), "单票已关联仓库出货，请先核对出库。"
        )


def guard_step(job, target, day):
    if target not in (
        Stage.LOADED,
        Stage.DEPARTED,
        Stage.ARRIVED,
        Stage.DELIVERED,
        Stage.CANCELLED,
    ):
        return
    r = job.releases.exclude(state="void").first()
    if r:
        ensure(target != Stage.CANCELLED, "请先处理仓库出货指令。")
        ensure(r.state == "sent", "请先核对仓库出库交接。")
        ensure(not day or day >= timezone.localdate(r.dispatched_at), "节点日期早于仓库发货。")


def check_job(cn, job, destination):
    if not job:
        return
    ensure(
        job.customer_id == cn.owner_id
        and job.origin == cn.warehouse.place
        and job.destination == destination,
        "出库单票与货主、起运仓或目的地不符。",
    )
    ensure(job.stage in (Stage.DRAFT, Stage.BOOKED), "仅允许关联未出运单票。")
    ensure(
        not job.order_batches.exclude(state="void").exists()
        and not job.releases.exclude(state="void").exists(),
        "单票已绑定发运批次或出库指令。",
    )


def sync(req, r):
    tasks(req, r)
    if r.exchange_for_id:
        from .returns import refresh_exchange

        refresh_exchange(req, r.exchange_for)
    if r.sale:
        orders.refresh(r.sale)
        changed_order(req, r.sale)
        record_event(req, r.sale, "warehouse_fulfilment", release=r.number, progress=r.state)


def check_order(r):
    c.applicable(r.contract)
    if r.sale_id:
        orders.ensure_ready(r.sale)
        ensure(
            c.today(r.contract.warehouse, r.due) <= r.sale.due, "销售交期已提前，请调整出货时限。"
        )


def create(board, d, sale=None):
    ensure((d["kind"] == "replacement") == bool(d.get("exchange_for")), "补发须从退货单发起。")
    cn = d["contract"]
    c.applicable(cn)
    ensure(d["release_after"] <= d["due"], "交付时限不得早于允许发货时间。")
    ensure(c.in_scope(cn, d["due"]), "交付日期超出合同期间。")
    check_job(cn, d["shipment"], d["destination"])
    eligible = {}
    if sale:
        orders.ensure_ready(sale)
        ensure(
            sale.kind == "sale"
            and sale.owner_id == cn.owner_id
            and sale.channel == d["channel"]
            and sale.destination == d["destination"],
            "销售订单货主、渠道或目的地不符。",
        )
        ensure(c.today(cn.warehouse, d["due"]) <= sale.due, "不得超过销售订单交付日。")
        eligible = {row.line: row for row in orders.items(sale)}
    lines = d.pop("items")
    ensure(len({v["line"] for v in lines}) == len(lines), "订单行重复。")
    r = board.add(Fulfilment, "WO", author=board.req.member, sale=sale, **d)
    for item in lines:
        p = item["product"]
        n = item["quantity"]
        ensure(p.owner_id == cn.owner_id and p.state == "active", "请核对商品和合同货主。")
        check_units(p, n)
        ensure(not item["cases"] or n % p.multiple == 0, "整包装数量须为包装倍数。")
        ensure(not item["serial"] or n == 1, "指定序列号时每行数量必须为一。")
        line = eligible.get(item["line"])
        if sale:
            ensure(
                line and line.product_id == p.pk and n <= orders.uncommitted(line),
                "销售订单行、商品或未承诺余量不符。",
            )
        if r.shipment:
            ensure(r.shipment.category == p.category, "货品与关联单票的货类不符。")
        board.add(Demand, order=r, sale_line=line, requested=n, **item)
    sync(board.req, r)
    return r


def set_status(board, r):
    pending = list(demands(r))
    status = (
        "reserved"
        if all(x.allocated == x.quantity for x in pending)
        else "partial"
        if any(x.allocated for x in pending)
        else "open"
    )
    if claims(r).filter(steps__state__in=("open", "issue")).exists():
        status = "waved"
    elif status == "reserved" and not claims(r).filter(state="reserved").exists():
        status = "picked"
    revise(r, state=status)
    tasks(board.req, r)


def unreserve(board, r, d, void=False):
    ensure(r.state in PRE_PICK, "拣选中不能撤回。")
    ensure(not r.scans.filter(reversal=None).exists(), "请先扫码退拣回库。")
    q = claims(r).filter(state="reserved")
    if q.exists():
        event = ledger.begin(board, r.contract, "unreserve", timezone.now(), d["evidence"], OUT, r)
        for claim in q:
            ledger.commit(board, event, claim.position, -claim.quantity)
            revise(claim, state="released", reason=d["evidence"])
        for item in demands(r):
            revise(item, allocated=0)
    if void:
        revise(r, state="void", closure=d["evidence"])
        sync(board.req, r)
    else:
        set_status(board, r)


def split(board, r, d):
    check_order(r)
    ensure(r.state == "partial", "请核对缺货量。")
    child = board.add(
        Fulfilment,
        "WO",
        split_from=r,
        author=board.req.member,
        **{k: getattr(r, k) for k in COPY},
        **d,
    )
    for x in demands(r):
        n = x.quantity - x.allocated
        if n:
            board.add(
                Demand,
                order=child,
                sale_line=x.sale_line,
                line=x.line,
                product=x.product,
                requested=n,
                quantity=n,
                **{k: getattr(x, k) for k in RULES},
            )
            revise(x, quantity=x.allocated)
    set_status(board, r)
    sync(board.req, child)
    record_event(board.req, child, "backorder", source=r.number, evidence=d["evidence"])
    return child

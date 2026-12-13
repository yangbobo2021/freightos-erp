# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Plan one physical handover per instruction and keep cross-system identities stable."""

from datetime import timedelta

from django.db.models import F, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..fulfilment import packing, shipping
from ..models import Stage
from ..movement import LANE_FIELDS, REVIEWED, Category, Direction, reached
from ..totals import fixed_totals
from . import places
from .models import CartageChange, RoadOrder

ORDERS = "road-orders"
KINDS = {
    "ltl": "零担|Less than truckload",
    "ftl": "整车|Truckload",
    "local": "同城|Local",
    "parcel": "包裹|Parcel",
    "import": "进口拖箱|Import dray",
    "export": "出口拖箱|Export dray",
    "prepull": "提前提箱|Pre-pull",
    "rail": "铁路接驳|Rail connection",
    "barge": "驳船接驳|Barge connection",
    "shuttle": "短驳|Shuttle",
    "empty": "空箱|Empty container",
    "chassis": "底盘转移|Chassis transfer",
    "landbridge": "陆桥|Land bridge",
}
STAGES = {
    "first": "集货段|First mile",
    "main": "干线|Linehaul",
    "last": "交付段|Final mile",
    "empty": "设备调配|Equipment repositioning",
}
STATES = {
    "open": "待派车|Unassigned",
    "planned": "已计划|Planned",
    "released": "已派车|Dispatched",
    "collected": "已提货|Collected",
    "issue": "交付异常|Issue",
    "complete": "已完成|Completed",
    "void": "已撤销|Cancelled",
}
TERMINAL = ("complete", "void")
DRAY = ("import", "export", "prepull", "empty")
OPTIONS = (
    "ready",
    "collect_by",
    "due_from",
    "due",
    "load_time",
    "unload_time",
    "pickup_ref",
    "delivery_ref",
)
FREIGHT = (
    "goods",
    "category",
    "packages",
    "weight",
    "volume",
    "pallets",
    "length",
    "width",
    "height",
    "low",
    "high",
    "equipment",
    "tare",
    "configuration",
)
JOINS = (
    "customer",
    "loading__warehouse",
    "unloading__warehouse",
    "container",
    "shipment",
    "previous",
    "chassis",
    "outbound__contract__warehouse",
)


def active(job):
    return job.cartage.exclude(state="void")


def guard_shipment(job, attrs):
    if job and any(
        k in attrs and attrs[k] != getattr(job, k)
        for k in (
            "customer",
            *LANE_FIELDS,
            "equipment",
            "quantity",
            "packages",
            "weight",
            "volume",
            "goods",
            "category",
        )
    ):
        ensure(not active(job).exists(), "已有陆侧委托，请先核对或撤销相应安排。")


def protect_box(box):
    if box:
        ensure(not box.cartage.exclude(state__in=TERMINAL).exists(), "该箱仍有未完成的陆侧交接。")


def guard_step(job, target, day):
    if target == Stage.CANCELLED:
        ensure(not active(job).exists(), "请先撤销陆侧委托。")
        return
    stages = {
        Stage.DEPARTED: ("first",),
        Stage.ARRIVED: ("first", "main"),
        Stage.DELIVERED: ("first", "main", "last"),
        Stage.CLOSED: tuple(STAGES),
    }.get(target)
    if not stages:
        return
    q = active(job).filter(purpose__in=stages)
    if target == Stage.CLOSED:
        from .models import RoadBill

        involved = RoadBill.objects.filter(Q(order__in=q) | Q(order=None, run__stops__order__in=q))
        ensure(
            not involved.filter(
                Q(state__in=["draft", "approved", "disputed"]) | Q(recheck=True)
            ).exists(),
            "请先核对未结公路账单或签收更正。",
        )
    ensure(not q.exclude(state="complete").exists(), "存在未完成的陆侧委托。")
    ensure(
        not q.exclude(disposition__in=("signed", "handed")).exists(), "有退回或未确认的陆侧交付。"
    )
    if day:
        latest = q.order_by("-completed").values_list("completed", flat=True).first()
        ensure(not latest or timezone.localdate(latest) <= day, "单票节点早于陆侧交接。")


def guard_outbound(r, *, delivery=False):
    q = r.cartage.exclude(state="void")
    if delivery:
        ensure(
            not q.exclude(state="complete", disposition__in=["signed", "handed"]).exists(),
            "请先核对关联公路交付。",
        )
    else:
        ensure(not q.exists(), "请先撤销对应陆侧委托。")


def windows(r):
    pickup = places.slots(r.loading, r.ready, r.collect_by, r.load_time, r.pickup_ref)
    drop = places.slots(r.unloading, r.due_from, r.due, r.unload_time, r.delivery_ref)
    ensure(
        pickup[0][0] + timedelta(minutes=r.load_time + r.unload_time) < drop[-1][1],
        "提货、运输与交货时间无法衔接。",
    )
    return pickup, drop


def prior(r):
    p = r.previous
    if not p:
        return
    ensure(
        p.state != "void"
        and p.customer_id == r.customer_id
        and p.shipment_id == r.shipment_id
        and p.container_id == r.container_id,
        "请核对上段委托、客户、单票与货柜。",
    )
    ensure(p.unloading_id == r.loading_id and p.due <= r.ready, "接驳场所或交接时间不匹配。")
    ensure(
        p.purpose == r.purpose
        or list(STAGES).index(p.purpose) < list(STAGES).index(r.purpose)
        or p.purpose == "empty",
        "请按交接顺序安排接驳。",
    )
    if "empty" not in (p.purpose, r.purpose):
        ensure(all(getattr(p, x) == getattr(r, x) for x in FREIGHT), "接驳段货物与上段不一致。")
    else:
        ensure(r.container_id and r.equipment == p.equipment, "空箱接驳须使用原货柜。")
    ensure(not r.outbound_id, "出库记录只绑定首段。")


def quantities(r):
    from ..carriage.guards import operator

    job = r.shipment
    operator(job, r.purpose)
    if not job or r.purpose == "empty":
        return
    current = r.previous and r.previous.purpose == r.purpose
    q = active(job).filter(purpose=r.purpose).exclude(pk=r.pk)
    roots = q.filter(Q(previous=None) | ~Q(previous__purpose=F("purpose")))
    if r.container_id and not current:
        ensure(
            not roots.filter(container=r.container).exists(),
            "同一委托阶段已安排该货柜，请用上段委托接驳。",
        )
    if current:
        return
    fields = ("packages", "weight", "volume")
    totals = fixed_totals(roots, "shipment_id", *fields).get(job.pk, (0, 0, 0))
    for key, total in zip(fields, totals, strict=True):
        limit = getattr(job, key)
        ensure(
            limit is not None and total + getattr(r, key) <= limit,
            "请补齐单票件重尺，分批安排不得超过该阶段货量。",
        )


def from_warehouse(r):
    out = r.outbound
    if not out:
        return
    ensure(
        out.state in ("ready", "sent") and out.vehicle and out.reviewer_id,
        "出库须已独立放行或出库。",
    )
    ensure(
        out.shipment_id == r.shipment_id
        and out.contract.owner_id == r.customer_id
        and out.contract.warehouse_id == r.loading.warehouse_id
        and out.destination == r.unloading.place,
        "请核对出库货主、单票、起运仓库和目的地。",
    )
    ensure(r.purpose != "empty" and r.ready >= out.release_after, "提货不得早于出库可放行时间。")
    totals = shipping.measures(list(packing.boxes(out)))
    ensure(
        all(getattr(r, key) == n for key, n in totals.items()), "件数、毛重和体积与仓库实装不符。"
    )
    ensure(
        not out.items.filter(quantity__gt=0).exclude(product__category=r.category).exists(),
        "请核对仓库商品与公路货类。",
    )


def cargo(r):
    ensure(r.packages > 0 and r.weight >= 0 and r.volume >= 0, "请核对件重尺。")
    ensure(not r.pallets or r.pallets <= r.packages, "托盘位不能大于件数。")
    ensure(r.category not in REVIEWED or r.clearances, "请登记特殊货物的独立核准依据。")
    sizes = [r.length, r.width, r.height]
    ensure(all(sizes) or not any(sizes), "请同时提供最大件外尺寸。")
    if r.low is not None or r.high is not None or r.category == Category.COLD:
        ensure(
            r.high is not None
            and r.low is not None
            and r.high >= r.low
            and (r.configuration == "reefer" or r.equipment.endswith("RF")),
            "请核对温控货厢或冷藏箱及温控要求。",
        )
    if r.kind in DRAY:
        ensure(r.container_id, "请关联实际使用的货柜。")
    if r.container_id:
        ensure(
            r.shipment_id
            and r.container.shipment_id == r.shipment_id
            and not r.container.returned
            and r.equipment == r.shipment.equipment,
            "货柜必须在用并与单票、箱型一致。",
        )
        ensure(r.tare and r.configuration == "container", "请提供箱皮重并选择集装箱承载。")
        unit = r.container.unit_records.exclude(state__in=("void", "returned")).first()
        if unit:
            ensure(
                r.tare == unit.tare and r.gross <= unit.gross_limit and r.volume <= unit.cube_limit,
                "请核对海运箱的皮重、总重和容积限制。",
            )
    else:
        ensure(
            not r.tare and not r.equipment and r.configuration != "container",
            "请核对箱型、箱号与皮重。",
        )
    if r.kind == "empty":
        ensure(
            r.packages == 1 and not r.weight and not r.volume and not r.pallets,
            "空箱按一个箱、零货物重量和体积登记。",
        )
    else:
        ensure(r.weight > 0, "请提供实际承运重量。")
    ensure(
        (r.kind in ("chassis", "empty")) == (r.purpose == "empty"),
        "空箱与底盘调配请标明设备调配阶段。",
    )
    if r.kind == "chassis":
        ensure(
            not r.container_id
            and r.chassis_id
            and r.chassis.kind == "chassis"
            and r.weight == r.chassis.tare
            and r.packages == 1
            and r.configuration == "prime"
            and r.exclusive,
            "调底盘须指明设备、自重并独占牵引。",
        )
    elif r.chassis_id or r.configuration == "prime":
        ensure(False, "牵引配置仅适用于底盘调配。")
    if r.kind in ("ftl", *DRAY) or r.container_id:
        ensure(r.exclusive, "整车或拖箱作业须独占。")


def job_check(r):
    j = r.shipment
    if not j:
        return
    ensure(
        j.customer_id == r.customer_id and j.stage not in (Stage.CANCELLED, Stage.CLOSED),
        "请核对在办单票和客户。",
    )
    if r.purpose != "empty":
        ensure(j.category == r.category, "请选择符合单票的货类。")
        if r.kind == "import":
            ensure(j.direction == Direction.IMPORT, "进口拖箱须关联进口单票。")
        if r.kind == "export":
            ensure(j.direction == Direction.EXPORT, "出口拖箱须关联出口单票。")
    quantities(r)


def validate(r):
    ensure(r.customer.active and r.loading_id != r.unloading_id, "请核对客户与起讫场所。")
    windows(r)
    prior(r)
    cargo(r)
    job_check(r)
    from_warehouse(r)


def task(board, r, *, alert=False):
    path = route(ORDERS, r.pk)
    resolve_action(board.req, path, "cartage", r.state)
    if r.state in TERMINAL:
        return
    title = (
        "场地或交接需核实"
        if alert
        else {
            "open": "安排取送",
            "planned": "核对派车",
            "released": "跟进提货",
            "collected": "跟进签收",
            "issue": "处理交付异常",
        }[r.state]
    )
    due = r.collect_by if r.state in ("open", "planned", "released") else r.due
    request_action(
        board.req,
        path,
        "cartage",
        r.number + " · " + title,
        shipment=r.shipment,
        due=timezone.localdate(due),
        urgent=alert or r.state == "issue" or r.priority == 1,
    )


def recheck(board, place):
    for order in (
        RoadOrder.objects.filter(Q(loading=place) | Q(unloading=place))
        .exclude(state__in=TERMINAL)
        .select_related(*JOINS)
    ):
        failed = False
        try:
            windows(order)
        except ValidationError:
            failed = True
        revise(order)
        task(board, order, alert=failed)


def create(board, d, source=None):
    now = timezone.now()
    ensure(d["collect_by"] > now and d["due"] > now, "请补充尚未过期的提送时段。")
    candidate = RoadOrder(workspace=board.ws, author=board.req.member, **d)
    validate(candidate)
    shipment = d.get("shipment")
    if shipment and candidate.purpose != "empty":
        ensure(
            not reached(
                shipment,
                {"first": Stage.DEPARTED, "main": Stage.ARRIVED, "last": Stage.DELIVERED}[
                    candidate.purpose
                ],
            ),
            "该单票已完成所选阶段。",
        )
    r = board.add(RoadOrder, "RO", author=board.req.member, **d, source=source or {})
    task(board, r)
    return r


def update(board, r, d, cancel=False):
    ensure(not r.onward.exclude(state="void").exists(), "请先处理接驳后段。")
    old = {
        k: (v.isoformat() if hasattr(v, "isoformat") else v)
        for k in OPTIONS
        if (v := getattr(r, k)) is not None
    }
    if cancel:
        revise(r, state="void", reason=d["evidence"])
        for x in r.aliases.filter(state="active"):
            revise(x, state="withdrawn", reason=d["evidence"], withdrawn_by=board.req.member)
    else:
        values = {k: d[k] for k in OPTIONS}
        ensure(values["collect_by"] > timezone.now(), "提货时段已过期。")
        for k, v in values.items():
            setattr(r, k, v)
        validate(r)
        revise(r)
    board.add(
        CartageChange,
        order=r,
        actor=board.req.member,
        change="void" if cancel else "retime",
        before=old,
        evidence=d["evidence"],
    )
    task(board, r)

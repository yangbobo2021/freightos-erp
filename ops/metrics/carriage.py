# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One movement per order and one cost per active payable link."""

from django.db.models import Count, Q
from django.utils import timezone

from ..carriage.models import RETIRED, CarrierOrder, CarrierPrice
from ..carriage.plans import PURPOSE
from ..carriage.service import STATES
from ..ledger import received
from ..money import formatted
from .definitions import (
    JOBS,
    Fact,
    Measure,
    Report,
    count,
    dim,
    distinct,
    extra,
    job_dimensions,
    lane,
    mean,
    rate,
)
from .desk import hours
from .porttime import stamp
from .profit import amount

DATES = {
    "created_at": "登记委托|Created",
    "collect_by": "约定取货截止|Collection deadline",
    "due_at": "约定交期|Delivery deadline",
    "collected_at": "实际提货|Collected",
    "received_at": "签收完成|Received in full",
}
DIMS = ("kind", "state", "service", "job", *JOBS)
RELATIONS = ("leg", "shipment__owner__user", "shipment__consol")


def dimensions(r):
    j = r.shipment
    d = job_dimensions(j)
    d.update(
        kind=dim(r.purpose, PURPOSE[r.purpose]),
        state=dim(r.state, STATES[r.state]),
        service=dim(r.service),
        carrier=dim(r.carrier),
        job=dim(j.pk, j.number),
        mode=dim(r.mode),
    )
    if r.leg_id:
        d.update(lane(r.leg))
    return d


def source(r):
    return f"/work/carrier-orders/{r.pk}"


def details(r):
    return [
        extra("单票|Job", r.shipment.number, f"/shipments/{r.shipment_id}"),
        extra("跟踪号|Tracking", r.tracking),
        *[extra(DATES[k], stamp(getattr(r, k))) for k in DATES],
        extra("预计交付|Forecast", stamp(r.forecast)),
        extra("实收 / 委托|Received / expected", f"{r.received} / {r.basis['packages']}"),
    ]


def movements(ws, q):
    now = timezone.now()
    rows = (
        CarrierOrder.objects.filter(workspace=ws, **q.window(q.by, True))
        .select_related(*RELATIONS)
        .annotate(
            receipts=Count("history", filter=Q(history__workspace=ws, history__action="receive")),
            from_notice=Count(
                "history__proof",
                filter=Q(
                    history__workspace=ws, history__action="receive", history__proof__workspace=ws
                ),
            ),
        )
        .order_by("-" + q.by, "pk")
    )
    for r in rows.iterator(chunk_size=300):
        completed = r.received_at
        active = r.state not in RETIRED
        outstanding = active and not completed
        actual = r.collected_at
        data = dict(
            jobs=(r.shipment_id,),
            receipts=r.receipts,
            from_notice=r.from_notice,
            signed_pieces=r.received,
            declined=r.state == "declined",
            cancelled=r.state == "void",
            received=bool(completed),
            open=bool(outstanding),
            partial=bool(outstanding and r.received),
            overdue=bool(outstanding and r.due_at < now),
            ontime=completed <= r.due_at if completed else None,
            appointment=r.ready_at <= actual <= r.collect_by if actual else None,
            issues=r.issues,
            holds=r.state == "hold",
            affected=bool(r.issues) if active else None,
            elapsed=hours(actual, completed),
            late_hours=hours(r.due_at, completed) if completed and completed > r.due_at else None,
        )
        yield Fact(
            timezone.localdate(getattr(r, q.by)),
            r.number,
            source(r),
            dimensions(r),
            data,
            details(r),
            f"{r.tracking} {r.shipment.number}".strip(),
        )


CARRIAGE = Report(
    "carriage",
    "承运履约|Carrier performance",
    "每次委托计一项，单票去重。只用已收齐委托的原定交期计算准时率。分段按本段路线，其余按全程，运输方式和承运人取自委托。|One row per order. Jobs are distinct. Compare completed receipts with initial deadlines. Mode and carrier belong to the order. Lanes use the leg when present.",
    DATES,
    DIMS,
    (
        count("orders", "委托数|Orders"),
        distinct("jobs", "涉及单票|Distinct jobs"),
        rate("ontime", "交付准时率|On-time delivery"),
        Measure("overdue", "逾期未完成|Overdue now"),
        rate("appointment", "按预约提货|Within pickup window"),
        Measure("received", "已收齐|Complete"),
        Measure("open", "待交接|Open"),
        Measure("partial", "部分签收|Partial receipts"),
        Measure(
            "receipts",
            "签收凭单数|Receipt count",
            note="按本委托实际签收记录逐张计数，含分批和已收齐。|Individual receipts, including partial handovers.",
        ),
        Measure("from_notice", "来自回单的签收凭单数|Receipts from notices"),
        Measure(
            "signed_pieces",
            "交接实收件数|Pieces handed over",
            note="按委托累计实收。跨多个运输段时同一件货可多次交接。|Signed pieces per order. A piece can be handed over on several legs.",
        ),
        Measure("declined", "拒单|Declined"),
        Measure("cancelled", "撤销|Cancelled"),
        Measure("holds", "异常暂停|On hold"),
        Measure("issues", "累计异常|Events"),
        rate(
            "affected",
            "发生异常比例|Orders with issues",
            "不含拒单与撤销。|Excludes declined and cancelled orders.",
        ),
        mean("elapsed", "平均交接时长|Pickup to final receipt", "小时|h"),
        mean(
            "late_hours",
            "平均延误时长|Mean late delay",
            "小时|h",
            "只计算已完成但迟到的委托。|Late completions only.",
        ),
    ),
    movements,
    "carrier",
)


def prices(ws, q):
    column = "order__" + q.by if q.by in DATES else q.by
    entries = CarrierPrice.objects.filter(workspace=ws, state="posted", **q.window(column, True))
    if not q.money.sheet:
        entries = entries.filter(charge__currency=q.money.target)
    rows = (
        entries.select_related("charge", *["order__" + k for k in RELATIONS])
        .prefetch_related("charge__payments")
        .order_by("-" + column, "pk")
    )
    for p in rows.iterator(chunk_size=240):
        r, c = p.order, p.charge
        unit = c.currency
        price = q.money.amount(p.selection["amount"], unit)
        original = q.money.amount(p.booked["amount"], unit)
        actual = q.money.amount(c.amount, unit) if c.state in ("invoiced", "paid") else None
        paid = q.money.amount(received(c), unit) if actual is not None else None
        data = dict(
            jobs=(r.shipment_id,),
            approved=price,
            linked=original,
            actual=actual,
            delta=actual - price if actual is not None else None,
            waiting=q.money.amount(c.amount, unit) if c.state == "estimated" else None,
            paid=paid,
            outstanding=actual - paid if actual is not None else None,
            void=c.state == "void",
            added=p.new_estimate,
            billed=actual is not None,
        )
        dims = dimensions(r)
        dims.update(currency=dim(unit), party=dim(c.party), item=dim(c.item))
        detail = [
            extra("费用|Payable", c.number, f"/charges/{c.pk}"),
            extra("账单号|Invoice", c.invoice),
            extra("报价依据|Offer", p.selection["quote"]),
            extra("核定原币|Approved", unit + " " + p.selection["amount"]),
            extra("关联时原币|Original", unit + " " + p.booked["amount"]),
            extra(
                "实际原币|Billed",
                unit + " " + formatted(c.amount, unit) if actual is not None else None,
            ),
            extra("版本|Revision", p.revision),
            *details(r),
        ]
        at = getattr(r, q.by) if q.by in DATES else getattr(p, q.by)
        yield Fact(
            timezone.localdate(at),
            r.number,
            source(r),
            dims,
            data,
            detail,
            " ".join(
                [c.number, c.invoice, r.tracking, p.selection["quote"], r.shipment.number]
            ).strip(),
        )


CARRIER_COST = Report(
    "carriercost",
    "承运成本|Carrier costs",
    "按当前关联的应付逐项核对。差额只计算已开账的当前金额减核定价。未开账及整笔冲销不参加实际额和差额计算。|One row per current payable link. Variance compares current billed amount with the approved offer. No actual or variance for estimates or fully reversed lines.",
    {"posted": "费用关联|Linked", "reviewed": "核定|Approved", **DATES},
    ("currency", "party", "item", *DIMS),
    (
        amount("approved", "核定金额|Approved"),
        amount("actual", "实际账单|Billed", observed=True),
        amount("delta", "实际减核定|Billed variance", observed=True),
        amount("outstanding", "尚未支付|Outstanding", observed=True),
        amount("linked", "关联时金额|At link"),
        amount("waiting", "待收单预估|Unbilled", observed=True),
        amount("paid", "已付|Paid", observed=True),
        count("orders", "关联笔数|Orders"),
        distinct("jobs", "涉及单票|Distinct jobs"),
        Measure("billed", "已开账|Billed lines"),
        Measure("added", "新增预估|New estimates"),
        Measure("void", "整笔冲销|Reversed"),
    ),
    prices,
    "carrier",
    commercial=True,
    financial=True,
)

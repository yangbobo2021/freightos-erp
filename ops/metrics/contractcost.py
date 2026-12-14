# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One row for each supplier/draw. Count a variance only when the two amounts are comparable."""

from django.db.models import DateField
from django.db.models.fields.json import KT
from django.db.models.functions import Cast
from django.utils import timezone

from ..contracts.models import Draw
from ..contracts.options import STRATEGIES
from ..contracts.procurement import STATUS, snapshot, with_checks
from .definitions import JOBS, Fact, Measure, Report, count, dim, distinct, extra, job_dimensions
from .profit import amount


def ledger(ws, q):
    query = Draw.objects.filter(workspace=ws, plan__workspace=ws)
    if q.by == "created":
        query = query.filter(**q.window("plan__created_at", True))
    elif q.by == "depart":
        query = query.filter(state="used", **q.window("departure"))
    else:
        query = query.annotate(scheduled=Cast(KT("basis__departure"), DateField())).filter(
            **q.window("scheduled")
        )
    if not q.money.sheet:
        query = query.filter(plan__currency=q.money.target)
    return with_checks(
        ws, query.select_related("shipment__owner__user", "shipment__consol", "quota__pool")
    )


def dimensions(d, g, phase):
    dims = job_dimensions(d.shipment)
    dims.update(
        job=dim(d.shipment_id, d.shipment.number),
        carrier=dim(d.quota.pool.carrier),
        currency=dim(g["currency"]),
        party=dim(g["party"]),
        strategy=dim(d.plan.strategy, STRATEGIES[d.plan.strategy]),
        state=dim(phase, STATUS[phase]),
        contract=dim(d.quota.pool_id, d.quota.pool.number + " · " + d.quota.pool.reference),
    )
    return dims


def observations(d, g, rows, fact, money):
    def convert(value):
        return money.amount(value, g["currency"]) if value is not None else None

    active = d.state != "released"
    phase = fact["status"]
    expected = convert(g["expected"])
    actual = convert(fact["actual"])
    comparable = phase == "issued"
    return dict(
        jobs=(d.shipment_id,),
        plans=(d.plan_id,),
        draws=(d.pk,),
        planned=expected if active else None,
        released=expected if not active else None,
        used=d.state == "used",
        held=d.state == "held",
        linked=convert(fact["linked"]) if active else None,
        unmatched=expected if phase == "unlinked" else None,
        unlinked=phase == "unlinked",
        waiting=convert(fact["waiting"]) if active else None,
        actual=actual if active else None,
        comparable=expected if comparable else None,
        variance=actual - expected if comparable else None,
        outstanding=convert(fact["outstanding"]) if active else None,
        released_billed=actual if not active else None,
        changed=active and g["changed"],
        complete=comparable,
        partial=phase == "partial",
        reversed=any(c["state"] == "void" for c in rows),
    )


def records(ws, q):
    for d in ledger(ws, q).iterator(chunk_size=96):
        plan = d.plan
        job = d.shipment
        link = f"/work/capacity-plans/{plan.pk}"
        day = (
            timezone.localdate(plan.created_at)
            if q.by == "created"
            else d.departure
            if q.by == "depart"
            else d.scheduled
        )
        for g, rows, fact in snapshot(d):
            dims = dimensions(d, g, fact["status"])
            values = observations(d, g, rows, fact, q.money)
            details = [
                extra("分配单|Carrier plan", plan.number, link),
                extra("单票|Shipment", job.number, f"/shipments/{job.pk}"),
                extra("配额流水|Draw", d.number, f"/work/draws/{d.pk}"),
                extra("客户协议|Quota", d.quota.number, f"/work/quotas/{d.quota_id}"),
                extra("采购估算|Est. buy", g["currency"] + " " + g["expected"]),
                extra("计划出发|Scheduled departure", d.basis["departure"]),
                extra("实际出发|Actual departure", d.departure if d.state == "used" else None),
            ]
            refs = [job.number, d.number, d.quota.number, d.quota.pool.reference]
            for c in rows:
                details.append(extra("应付|Payable", c["number"], f"/charges/{c['id']}"))
                refs.extend((c["number"], c["invoice"]))
                if b := c["bill"]:
                    details.append(extra("账单|Bill", b["number"], f"/bills/{b['id']}"))
                    refs.append(b["number"])
            yield Fact(day, plan.number, link, dims, values, details, " ".join(filter(None, refs)))


CONTRACT_COST = Report(
    "contractcost",
    "合同采购核对|Contract purchases",
    "每笔占用按供应商分组。计划与实际不含退还记录。仅全部开账、无暂停和冲销的组计入差额。按原币或选定汇率比较含税金额。|One supplier per draw. Released space is separate. Variance requires every linked line to be billed without holds or reversals. Gross amounts use one currency or the selected rate sheet.",
    {
        "created": "分配确认日|Plan confirmed",
        "etd": "原计划出发|Scheduled departure",
        "depart": "实际出发|Actual departure",
    },
    ("currency", "party", "contract", "job", "state", "strategy", *JOBS),
    (
        amount("planned", "有效采购估算|Active planned buy", observed=True),
        amount("unmatched", "未关联采购估算|Unmatched plan", observed=True),
        amount("actual", "已开账金额|Billed", observed=True),
        amount(
            "variance",
            "实际减可比估算|Purchase variance",
            "仅对齐账的同一组供应商费用逐组比较。|Only fully billed supplier groups contribute.",
            observed=True,
        ),
        amount("comparable", "可比采购估算|Comparable plan", observed=True),
        amount("linked", "关联时金额|At link", observed=True),
        amount("waiting", "未开账预估|Unbilled linked charges", observed=True),
        amount("outstanding", "尚未支付|Outstanding", observed=True),
        amount("released", "退还采购估算|Released plan", observed=True),
        amount("released_billed", "退还后仍开账|Billed after release", observed=True),
        distinct("plans", "分配批次|Plans"),
        distinct("draws", "预留记录|Draws"),
        distinct("jobs", "业务票数|Shipments"),
        count("purchases", "采购组数|Purchases"),
        Measure("held", "预留中组数|Groups held"),
        Measure("used", "已启运组数|Groups departed"),
        Measure("changed", "货量变化组数|Quantity changed"),
        Measure("unlinked", "待关联组数|Unlinked groups"),
        Measure("complete", "可比组数|Comparable groups"),
        Measure("partial", "部分开账组数|Part billed"),
        Measure("reversed", "含冲销或作废组数|Groups with reversals"),
    ),
    records,
    "carrier",
    commercial=True,
    financial=True,
)

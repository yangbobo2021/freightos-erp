# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Capacity is a shared finite resource. Write only under the office transaction lock."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from django.db.models import Q
from django.utils import timezone

from ..access import Conflict, next_number, record_event, revise
from ..boards.freight import amount_text as fmt
from ..boards.freight import ensure
from ..models import Stage
from ..movement import LANE_FIELDS
from ..pricing import quantity
from .calendar import Route
from .models import Draw

ZERO = Decimal(0)


def private_rates(customer_id):
    return (
        Q(agreement__isnull=True)
        | Q(agreement__quota__customer__isnull=True)
        | Q(agreement__quota__customer_id=customer_id)
    )


def used(pool, excluding=None):
    q = Draw.objects.filter(quota__pool=pool).exclude(state="released")
    if excluding:
        q = q.exclude(pk=excluding.pk)
    from ..totals import fixed_totals

    return {k: x[0] for k, x in fixed_totals(q, "quota_id", "quantity").items()}


class Balance:
    def __init__(self, pool, excluding=None):
        self.pool = pool
        self.used = used(pool, excluding)
        self.taken = sum(self.used.values(), ZERO)
        self.free = pool.total - self.taken
        self.reserved = {
            q.pk: max(q.reserved - self.used.get(q.pk, ZERO), ZERO)
            for q in pool.quotas.all()
            if q.state == "active"
        }
        self.protected = sum(self.reserved.values(), ZERO)

    def available(self, quota):
        if self.pool.state != "active" or quota.state != "active":
            return ZERO
        unclaimed = self.free - self.protected + self.reserved.get(quota.pk, ZERO)
        return max(ZERO, min(quota.ceiling - self.used.get(quota.pk, ZERO), unclaimed))


def load(pool, record):
    if pool.measure == "unit":
        return Decimal(record.quantity)
    return quantity(
        SimpleNamespace(
            basis=pool.measure,
            divisor=pool.divisor,
            increment=pool.increment,
            weight=record.weight,
            volume=record.volume,
        )
    )


def summary(revision, customer_id=None):
    if not revision:
        return None
    q = revision.quota
    pool = q.pool
    return dict(
        id=q.pk,
        number=q.number,
        customer=q.customer_id,
        customer_name=q.customer.name if q.customer_id else "",
        pool=pool.number,
        reference=pool.reference,
        revision=revision.seq,
        state=revision.state,
        measure=pool.measure,
        remaining=fmt(Balance(pool).available(q)),
        extras=revision.extras,
    )


def match(quota, job):
    pool = quota.pool
    ensure(quota.state == "active" and pool.state == "active", "所选协议已停用。")
    ensure(
        not quota.customer_id or (job.customer_id == quota.customer_id and quota.customer.active),
        "此协议不适用于所选客户。",
    )
    ensure(
        all(getattr(job, k) == getattr(pool, k) for k in (*LANE_FIELDS, "equipment"))
        and job.category == quota.category,
        "单票或报价的线路、装载单元及货类与协议不符。",
    )


def projection(
    quota, job, deadline=None, *, excluding=None, route=None, ledger=None, ready=None, fixed=None
):
    match(quota, job)
    pool = quota.pool
    amount = load(pool, job)
    ensure(amount > 0, "请补充协议计量所需的货量。")
    schedule = route or Route(pool)
    if ready is None:
        ready = max(schedule.today(), job.ready_on or schedule.today())
    itinerary = schedule.plan(ready, deadline, fixed=fixed)
    balance = ledger or Balance(pool, excluding)
    free = balance.available(quota)
    return dict(
        **itinerary,
        quota=quota.pk,
        number=quota.number,
        pool=pool.number,
        measure=pool.measure,
        amount=fmt(amount),
        remaining=fmt(free),
        after=fmt(free - amount),
        capacity_ok=amount <= free,
        protected=fmt(balance.reserved.get(quota.pk, ZERO)),
        customer=quota.customer_id,
        pool_version=pool.version,
        quota_version=quota.version,
    )


def bookable(result):
    ensure(result["within"], "首程计划出发日超出合同期间。")
    ensure(result["capacity_ok"], "协议剩余不足，请重新核对总舱位、其他保障量和本客户上限。")
    ensure(result["on_time"], "计划晚于交期。")


def commercial(rate, quote, check=True, **params):
    v = getattr(rate, "agreement", None)
    if not v:
        return None
    today = timezone.localdate()
    ensure(
        v.state == "active" and rate.active and rate.valid_from <= today <= rate.valid_until,
        "协议价已变更或停用，请重新报价。",
    )
    ensure(quote.sell == rate.sell and quote.buy == rate.buy, "协议报价请沿用已审定的买卖价。")
    ensure(quote.surcharges[: len(v.extras)] == v.extras, "请保留协议包含的服务费及先后顺序。")
    info = projection(v.quota, quote, **params)
    info.update(
        revision=v.seq,
        rate=rate.pk,
        rate_version=rate.version,
        reference=v.quota.pool.reference,
        extras_count=len(v.extras),
    )
    info["within"] = info["within"] and info["departure"] <= str(rate.valid_until)
    if check:
        bookable(info)
    return info


def confirm(quote):
    if not quote.rate_id or not hasattr(quote.rate, "agreement"):
        return
    fresh = commercial(quote.rate, quote)
    original = quote.contract_snapshot
    if any(
        fresh[k] != original.get(k)
        for k in (
            "quota",
            "revision",
            "rate",
            "rate_version",
            "departure",
            "arrival",
            "schedule",
            "amount",
            "calendar_version",
        )
    ):
        raise Conflict("日历、出运日或协议条件已改变，请重新确认报价。")
    return fresh


def draw(req, quota, job, info, evidence, tariff=None, *, plan=None):
    bookable(info)
    ensure(
        job.stage in (Stage.DRAFT, Stage.BOOKED) and job.customer.active,
        "只可为未装载的有效单票预留。",
    )
    ensure(not job.allotments.exclude(state="released").exists(), "该单票已有可用配额。")
    if job.consol_id:
        verify_consol(quota.pool, job.consol)
    entry = Draw.objects.create(
        workspace=req.workspace,
        number=next_number(req.workspace, "QD"),
        quota=quota,
        shipment=job,
        plan=plan,
        tariff=tariff,
        basis=info,
        quantity=Decimal(info["amount"]),
        departure=date.fromisoformat(info["departure"]),
        arrival=date.fromisoformat(info["arrival"]),
        evidence=evidence,
    )
    record_event(
        req,
        entry,
        "reserve",
        shipment=job.number,
        agreement=quota.number,
        amount=entry.quantity,
        evidence=evidence,
    )
    record_event(
        req, job, "capacity", draw=entry.number, measure=quota.pool.measure, amount=entry.quantity
    )
    return entry


def verify_consol(pool, consol):
    ensure(
        pool.carrier.casefold().strip() == consol.carrier.casefold().strip(),
        "合同承运人和集运不符。",
    )
    ensure(pool.start <= consol.etd <= pool.end, "实际集运出发日期不在配额期间内。")


def current(job):
    return job.allotments.exclude(state="released").select_related("quota__pool").first()


def protect(job, changes):
    if not job:
        return
    entry = current(job)
    if not entry:
        return
    pool = entry.quota.pool
    for k in ("customer", *LANE_FIELDS, "category", "equipment"):
        ensure(
            k not in changes or changes[k] == getattr(job, k),
            "单票已有合同舱位，请保留客户和线路。",
        )
    if changes.get("consol"):
        verify_consol(pool, changes["consol"])
    if any(k in changes for k in ("quantity", "weight", "volume", "ready_on")):
        updated = SimpleNamespace(
            **{
                k: changes.get(k, getattr(job, k))
                for k in ("quantity", "weight", "volume", "ready_on")
            }
        )
        ensure(
            not updated.ready_on or updated.ready_on <= entry.departure, "备货晚于配额出发时间。"
        )
        ensure(
            ZERO < load(pool, updated) <= entry.quantity, "当前货量超过合同占用量，请先调整预留。"
        )


def release(req, entry, evidence):
    ensure(entry.state == "held", "配额已使用或已退还。")
    revise(entry, state="released", release=evidence)
    record_event(req, entry, "release", quantity=entry.quantity, evidence=evidence)


def milestone(req, job, stage, day, evidence):
    if stage not in (Stage.CANCELLED, Stage.DEPARTED, Stage.BOOKED):
        return
    entry = current(job)
    if not entry:
        return
    if stage == Stage.CANCELLED:
        release(req, entry, evidence)
        return
    pool = entry.quota.pool
    verify_consol(pool, job.consol)
    amount = load(pool, job)
    ensure(ZERO < amount <= entry.quantity, "实际货量超出合同配额。")
    if stage == Stage.DEPARTED:
        ensure(pool.start <= day <= pool.end, "实际出发日不在合同期间。")
        previous = entry.quantity
        revise(entry, state="used", quantity=amount, departure=day)
        record_event(
            req, entry, "use", amount=amount, planned=previous, departure=day, evidence=evidence
        )


def check_master(consol, *, carrier=None, departure=None):
    if not consol:
        return
    effective = SimpleNamespace(
        carrier=consol.carrier if carrier is None else carrier, etd=departure or consol.etd
    )
    for row in (
        Draw.objects.filter(shipment__consol=consol)
        .exclude(state="released")
        .select_related("quota__pool")
    ):
        verify_consol(row.quota.pool, effective)

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One custodian per movement, even when a separate operator package is available."""

from django.utils import timezone

from ..boards.freight import ensure
from ..localization import message as localized
from ..models import Stage
from ..movement import LANE_FIELDS
from ..product import tracked
from .models import RETIRED

LOCKED = (
    "customer",
    *LANE_FIELDS,
    "goods",
    "category",
    "packages",
    "weight",
    "volume",
    "equipment",
    "quantity",
    "ready_on",
)


def active(job):
    return job.carrier_orders.exclude(state__in=RETIRED)


def protect(job, attrs):
    if any(k in attrs and attrs[k] != getattr(job, k) for k in LOCKED):
        ensure(not active(job).exists(), "本票已有外包运输委托，请先处理已约定的路线与货物。")
    if (
        "consol" in attrs
        and getattr(attrs["consol"], "pk", None) != job.consol_id
        and active(job).filter(purpose="main").exists()
    ):
        ensure(
            not job.consol_id
            and attrs["consol"]
            and attrs["consol"].carrier.casefold()
            == active(job).get(purpose="main").carrier.casefold(),
            "请核对干线委托的承运方与主单。",
        )


def child(job, cargo):
    rows = active(job)
    if not cargo:
        rows = rows.filter(purpose__in=("main", "leg"))
    ensure(not rows.exists(), "外包委托已核对货物和分段，请保留原始记录。")


def operator(job, purpose, leg=None):
    if not job or purpose == "empty":
        return
    rows = active(job)
    if leg:
        rows = rows.filter(leg=leg)
    elif purpose == "main":
        rows = rows.filter(purpose__in=("main", "leg"))
    else:
        rows = rows.filter(purpose=purpose)
    ensure(not rows.exists(), "该阶段已安排外包运输，请核对承运委托。")


def conflict(job, purpose, leg=None):
    if active(job).filter(purpose=purpose, leg=leg).exists():
        return True
    if (
        tracked(job.workspace, "road")
        and job.cartage.filter(purpose="main" if leg else purpose).exclude(state="void").exists()
    ):
        return True
    if purpose in ("leg", "main"):
        if purpose == "main" and job.sea_parts.filter(active=True).exists():
            return True
        if job.hub_plans.exclude(state="void").exists():
            return True
        for key in ("rail", "river"):
            if (
                tracked(job.workspace, key)
                and getattr(job, key + "_orders").filter(leg=leg).exclude(state="void").exists()
            ):
                return True
    return False


def guard_step(job, target, day, prospective=False):
    if target == Stage.BOOKED:
        return
    rows = list(active(job))
    if not rows:
        return
    if target == Stage.CANCELLED:
        ensure(not rows, "请先撤销外包委托，已实际交接的运输需保留单票。")
    for r in rows:
        needs = (
            target == Stage.CLOSED
            or target in (Stage.LOADED, Stage.DEPARTED)
            and r.purpose == "first"
            or target == Stage.ARRIVED
            and r.purpose in ("main", "leg")
            or target == Stage.DELIVERED
            and r.purpose == "last"
            and not prospective
        )
        if needs:
            ensure(r.state == "done", localized("{0} · 请先完成外包交接。", r.number))
            ensure(
                not day or day >= timezone.localdate(r.received_at),
                localized("{0} · 日期早于委托签收。", r.number),
            )
        if target == Stage.DEPARTED and (r.purpose == "main" or (r.leg_id and r.leg.sequence == 1)):
            ensure(
                r.collected_at and r.state in ("moving", "done"),
                localized("{0} · 请在承运委托登记首段实际取货。", r.number),
            )
            ensure(
                not day or day == timezone.localdate(r.collected_at),
                "全程启运日与委托承运事实不符。",
            )


def release_for_delivery(job, at):
    from ..air.guards import linked
    from ..operator_hooks import customs_release
    from ..sea.guards import for_job
    from ..transport import validate_step

    day = timezone.localdate(at)
    validate_step(job, Stage.DELIVERED, day, prospective=True)
    customs_release(job, at=at)
    house = linked(job)
    if house:
        ensure(house.released_at and house.released_at <= at, "请先核实航空分单放货时刻。")
    if booking := for_job(job):
        from ..sea.bill_control import require_papers
        from ..sea.loads import last, validate_total

        require_papers(booking, job, kind="collection", at=at)
        for unit in validate_total(job):
            for stage in ("out", "custody", "stripped"):
                when = last(unit, stage)
                if when:
                    ensure(when.at <= at, localized("{0} · 派送提货早于出场或转交。", unit.code))
    previous = active(job).filter(purpose__in=("main", "leg"), received_at__gt=at)
    ensure(
        not previous.exists() and not job.legs.filter(void_reason="", arrived_at__gt=at).exists(),
        "派送提货早于干线到达。",
    )


def first_handover(job, at):
    ensure(
        not active(job).filter(purpose="first").exclude(state="done", received_at__lte=at).exists(),
        "请核对委托取货的签收凭据，交接须在本次操作之前完成。",
    )


def start_haul(job, at):
    """Day-level job milestones alone cannot order events within a day."""
    from ..operator_hooks import customs_release

    first_handover(job, at)
    customs_release(job, "export", at)


def origin_recorded(job):
    if job.mode == "air":
        from ..air.guards import linked

        h = linked(job)
        return (
            h
            and h.loads.filter(
                pieces__gt=0, booking__hops__active=True, booking__hops__accepted__isnull=False
            ).exists()
        )
    if job.mode in ("ocean", "river", "multimodal"):
        from ..sea.models import Stuffing

        return (
            Stuffing.objects.filter(part__shipment=job, part__active=True, voided="")
            .exclude(unit__state="advised")
            .exists()
        )
    return False


def master(c, attrs):
    if c and c.carrier != attrs.get("carrier", c.carrier):
        from .models import CarrierOrder

        ensure(
            not CarrierOrder.objects.filter(shipment__consol=c, purpose="main")
            .exclude(state__in=RETIRED)
            .exists(),
            "存在有效的承运委托，请保留主单原承运人。",
        )

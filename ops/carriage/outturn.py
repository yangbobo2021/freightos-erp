# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Connect resolved shortage evidence to the exact consignment authorized for delivery."""

from datetime import datetime

from django.utils import timezone

from ..access import Conflict, next_number, record_event, revise
from ..boards.base import note, route
from ..boards.duties import request_action, resolve_action
from ..boards.forms import pair
from ..boards.freight import ensure
from ..models import Stage
from .models import RETIRED, DeliveryVariance

SLUG = "delivery-variances"
DUTY = "delivery-quantity"
STATUSES = {
    "open": "待核实|Verify scope",
    "review": "待核准|Awaiting approval",
    "approved": "已核准|Approved",
    "delivered": "已签收|Delivered",
    "undelivered": "未交付结案|Closed without delivery",
}


def destination(job):
    return job.carrier_orders.filter(purpose="last").exclude(state__in=RETIRED).first()


def case(job):
    return DeliveryVariance.objects.filter(workspace_id=job.workspace_id, shipment=job).first()


def url(entry):
    return route(SLUG, entry.pk)


def require_count(job):
    ensure(job.packages, "本票已有点收差异，请先核实原委托件数。")


def hub(job):
    plan = job.hub_plans.filter(workspace_id=job.workspace_id, state="done").first()
    if not plan:
        return
    require_count(job)
    affected = []
    count = job.packages
    for p in (
        plan.passages.filter(state="done").select_related("leg", "run").order_by("leg__sequence")
    ):
        if p.forwarded < count:
            from ..hubs.custody import tally

            received, damaged, _ = tally(p)
            affected.append(
                dict(
                    name=p.run.number,
                    link=route("hub-runs", p.run_id),
                    before=count,
                    received=received,
                    damaged=damaged,
                    after=p.forwarded,
                    pieces=p.forwarded,
                    when=p.released_at.isoformat(),
                    reference=plan.number,
                )
            )
        count = p.forwarded
        when = p.released_at
    if affected:
        return dict(
            kind="hub",
            id=plan.pk,
            number=plan.number,
            link=route("hub-plans", plan.pk),
            min=count,
            max=count,
            at=when.isoformat(),
            rows=affected,
        )


def sea(job):
    from ..sea.models import SeaClaim

    claims = (
        SeaClaim.objects.filter(
            workspace_id=job.workspace_id,
            item__part__shipment=job,
            item__part__active=True,
            item__voided="",
        )
        .exclude(item__unit__state="void")
        .select_related("item__unit", "item__line")
        .order_by("pk")
    )
    rows = []
    floor = ceiling = job.packages
    at = None
    for c in claims:
        if c.state == "open":
            return
        require_count(job)
        item = c.item
        at = max(at, c.closed_at) if at else c.closed_at
        # Recovered combines missing and damaged units. Do not assume that repairing a
        # damaged piece adds another physical piece. The operator verifies the final tally.
        present = min(item.packages, item.received + c.recovered)
        intact = min(item.packages, item.received - item.damaged + c.recovered)
        floor -= item.packages - intact
        ceiling -= item.packages - present
        rows.append(
            dict(
                id=c.pk,
                version=c.version,
                state=c.state,
                name=c.number,
                link=route("sea-claims", c.pk),
                reference=item.unit.code,
                before=item.packages,
                after=intact,
                pieces=present,
                received=item.received,
                damaged=item.damaged,
                recovered=c.recovered,
                marks=item.marks,
                goods=item.line.goods if item.line_id else job.goods,
                when=c.closed_at.isoformat(),
            )
        )
    if rows and floor < job.packages:
        return dict(kind="sea", at=at.isoformat(), min=floor, max=ceiling, rows=rows)


def air(job):
    if job.mode != "air":
        return
    from ..air.models import AirIncident

    rows = []
    available = job.packages
    cases = (
        AirIncident.objects.filter(
            workspace_id=job.workspace_id,
            house__shipment=job,
            house__file__state__in=("reconciled", "released", "completed"),
            kind="short",
            state="claim",
            hop__active=True,
        )
        .select_related("house__file", "hop__flight")
        .order_by("pk")
    )
    for c in cases:
        require_count(job)
        # Each batch is a separate allocation, never a replacement for another house.
        source = next(s for s in c.hop.tallies if s["house"] == c.house.label)
        present = source["pieces"] + c.recovered
        available -= c.pieces - c.recovered
        rows.append(
            dict(
                id=c.pk,
                version=c.version,
                name=c.number,
                link=route("air-incidents", c.pk),
                reference=c.hop.flight.code,
                before=source["expected"],
                received=source["pieces"],
                recovered=c.recovered,
                after=present,
                pieces=present,
                goods=job.goods,
                marks=c.house.label,
                when=c.history[-1]["at"],
            )
        )
    if rows:
        return dict(
            kind="air",
            at=c.house.file.received.isoformat(),
            min=available,
            max=available,
            rows=rows,
        )


def facts(job):
    evidence = [item for item in (hub(job), sea(job), air(job)) if item]
    if not evidence:
        return
    return dict(
        booked=job.packages,
        minimum=min(x["min"] for x in evidence),
        maximum=min(x["max"] for x in evidence),
        latest=max(datetime.fromisoformat(x["at"]) for x in evidence).isoformat(),
        sources=evidence,
    )


def track(req, entry, action, evidence, **values):
    return [
        *entry.history,
        dict(
            action=action,
            at=timezone.now().isoformat(),
            actor=req.user.username,
            edition=entry.edition,
            evidence=evidence,
            **values,
        ),
    ]


def duty(req, r, why):
    # Mark an open dispatch screen as stale, including a prior amendment form.
    order = destination(r.shipment)
    if order and order.state != "done":
        revise(order)
    target = url(r)
    resolve_action(req, target, DUTY, why)
    if r.state not in ("open", "review"):
        return
    job = r.shipment
    if not r.basis["maximum"]:
        prompt = " · 复核未交付结案" if r.state == "review" else " · 核实无货可交及处置"
    else:
        prompt = " · 请另一位主管核准交付范围" if r.state == "review" else " · 核实短少后的派送数量"
    request_action(
        req,
        target,
        DUTY,
        job.number + prompt,
        f"{r.number} · 原委托 {job.packages} 件 · 可交上限 {r.basis['maximum']} 件",
        shipment=job,
        owner=job.owner if r.state == "open" else None,
    )


def sync(req, job):
    if job.stage in (Stage.DELIVERED, *Stage.terminal()):
        return
    basis = facts(job)
    if not basis:
        return
    r = case(job)
    if r and r.basis == basis:
        return r
    if not r:
        r = DeliveryVariance.objects.create(
            workspace=req.workspace,
            shipment=job,
            number=next_number(req.workspace, "DH"),
            basis=basis,
        )
    else:
        revise(
            r,
            state="open",
            basis=basis,
            reviewer=None,
            verified=None,
            applicant=None,
            contents={},
            history=track(req, r, "recheck", "", basis=r.basis),
        )
    record_event(
        req, r, "scope_open", job=job.number, booked=job.packages, maximum=basis["maximum"]
    )
    # A short outturn changes the next job action, even though the booked weights stay intact.
    revise(job)
    duty(req, r, "点收凭据更新")
    return r


def current(r):
    ensure(
        r.shipment.stage not in (Stage.DELIVERED, *Stage.terminal()),
        "单票已签收或结束。",
    )
    if r.basis != facts(r.shipment):
        raise Conflict("点收或核准件数已变化，请刷新交付核对。")


def investigating(job):
    from ..sea.models import SeaClaim

    if job.mode == "air":
        from ..air.models import AirIncident

        return AirIncident.objects.filter(
            house__shipment=job,
            house__file__state="open",
            kind="short",
            state__in=("open", "claim"),
        ).exists()
    return (
        job.mode in ("ocean", "river", "multimodal")
        and SeaClaim.objects.filter(item__part__shipment=job, state="open").exists()
    )


def ready(job):
    r = case(job)
    if not r:
        ensure(not facts(job), "本票有历史到货差异，请先从短少交付建立核对。")
        return
    current(r)
    ensure(r.state == "approved", "请先核准短少后的实际交付范围。")
    return r


def guard(job, target, day, prospective):
    if target != Stage.DELIVERED:
        return
    r = ready(job)
    if r:
        ensure(not day or day >= timezone.localdate(r.verified), "签收日期早于交付范围的核准日期。")
        order = destination(job)
        if order:
            ensure(aligned(order, r), "请先按核准范围更正末端委托。")
        elif not prospective:
            ensure(r.contents.get("receipt"), "请在短少交付核对实收件数并登记签收凭单。")


def signed(req, job, event):
    r = case(job)
    if r and r.state == "approved":
        revise(
            r,
            state="delivered",
            history=track(req, r, "delivered", event.evidence, date=str(event.occurred_on)),
        )
        record_event(
            req, r, "signed", job=job.number, pieces=r.contents["packages"], milestone=event.pk
        )


def marker(r):
    return dict(id=r.pk, number=r.number, edition=r.edition)


def assignment(r):
    return {key: r.contents[key] for key in ("packages", "weight", "volume", "goods")} | dict(
        variance=marker(r)
    )


def aligned(order, r):
    return r.state in ("approved", "delivered") and all(
        order.basis.get(k) == v for k, v in assignment(r).items()
    )


def bind(order, d):
    if order.purpose != "last":
        return
    ensure(not investigating(order.shipment), "请先解决点收差异。")
    r = ready(order.shipment)
    if r:
        ensure(aligned(order, r), "请先按核准范围更正末端委托。")
        ensure(d["at"] >= r.verified, "交接时间早于交付范围核准。")


def instructions(r):
    if r.purpose != "last":
        return
    entry = case(r.shipment)
    if entry and not aligned(r, entry):
        return entry


def held(order):
    return order.purpose == "last" and (investigating(order.shipment) or bool(instructions(order)))


def notices(job):
    entry = case(job)
    if not entry:
        return []
    if entry.state == "undelivered":
        return [
            note(
                "未交付结案，未登记签收。|Closed without delivery. No receipt recorded.",
                "info",
                url(entry),
            )
        ]
    if entry.state in ("open", "review"):
        return [
            note(
                "请核实短少货物的交付范围。|Check the short delivery before dispatch.",
                "warning",
                url(entry),
            )
        ]
    return [note("查看已核准的交付件数。|View approved delivery quantities.", "info", url(entry))]


def pieces(count):
    return f"{count} piece" if count == 1 else f"{count} pieces"


def summary(scope, en):
    """Wording safe for review by staff or for inclusion in a customer draft."""
    booked = scope["booked"]
    count = scope["released"]
    if scope["state"] == "undelivered":
        return (
            f"原委托 {booked} 件，未交付结案，未登记签收。",
            f"The original booking was for {pieces(booked)}. This shipment was closed without delivery. No receipt was recorded.",
        )[en]
    if count is None:
        return (
            f"原委托 {booked} 件，实际可交件数正在核实。",
            f"The original booking was for {pieces(booked)}. We are checking the quantity available for delivery.",
        )[en]
    if scope["state"] == "delivered":
        return (
            f"原委托 {booked} 件，实际签收 {count} 件。",
            f"The original booking was for {pieces(booked)}. The receipt confirms {pieces(count)}.",
        )[en]
    return (
        f"原委托 {booked} 件，核准交付 {count} 件，尚未完成签收。",
        f"The original booking was for {pieces(booked)}. Delivery of {pieces(count)} is approved. Final receipt is pending.",
    )[en]


def public(job):
    r = case(job)
    if not r:
        return
    order = destination(job) if r.state == "approved" else None
    return dict(
        id=r.pk,
        version=r.version,
        amend=bool(order and not aligned(order, r)),
        number=r.number,
        link=url(r),
        state=r.state,
        status=pair(STATUSES[r.state]),
        booked=r.basis["booked"],
        maximum=r.basis["maximum"],
        released=r.contents.get("packages") if r.verified and r.state != "undelivered" else None,
    )

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Per-house handovers. No other customer's goods or house paper is returned."""

from collections import Counter

from django.db.models import Q
from django.utils import timezone

from ..boards.forms import pair
from ..models import Stage
from ..movement import next_step
from .instructions import BILLS, CONTROLLED
from .loads import STATUS
from .models import SeaClaim, SeaPart
from .service import BOOKING, SERVICE, changed


def action(title, kind, item):
    return dict(title=pair(title), to=f"/work/{kind}/{item['id']}")


def handover(job, plan, complete, stage):
    def booking(title):
        return action(title, "ocean-bookings", plan)

    def unit(row, title):
        return action(title, "sea-units", row)

    if not stage:
        return
    if plan["review"]:
        return booking("核对订舱变更|Review booking change")
    if plan["state"] in ("draft", "change"):
        return booking("核对预配与申请|Check planned booking")
    if plan["state"] in ("requested", "cancelling"):
        return booking("核实承运回执|Verify carrier response")
    units = plan["units"]
    docs = plan["papers"]
    if stage in (Stage.LOADED, Stage.DEPARTED):
        for u in units:
            if u["state"] == "advised":
                return booking("核实上游装船|Verify origin loading")
            if u["state"] == "open":
                return unit(u, "核对实装与封志|Check contents and seal")
        if not complete:
            return booking("核对分装数量|Reconcile packing")
    if stage == Stage.DEPARTED:
        for u in units:
            if u["state"] in ("sealed", "gated"):
                return unit(u, "核对进场与装船|Review gate and loading")
        if len(docs) < (1 if job.direct else 2):
            return booking("核对运输单证|Review bills")
        for b in docs:
            if b["state"] not in ("sent", "approved", *CONTROLLED):
                return action("复核补料或预报|Review instructions", "ocean-bills", b)
    if stage == Stage.ARRIVED and any(u["state"] == "aboard" for u in units):
        return booking("核对实际到港|Review vessel arrival")
    if stage in (Stage.DELIVERED, Stage.CLOSED):
        for u in units:
            if u["state"] == "aboard":
                return unit(u, "登记卸船|Record discharge")
            if u["awaiting"]:
                return unit(u, "核对转场接收|Confirm custody receipt")
        if stage == Stage.DELIVERED:
            for b in docs:
                if b["state"] != "released":
                    return action("核对放货指令|Check delivery order", "ocean-bills", b)
        for u in units:
            if u["state"] == "landed":
                return unit(u, "核对提离条件|Check gate-out conditions")
            if u["state"] == "out" and (plan["service"] != "fcl" or stage == Stage.CLOSED):
                return unit(u, "拆箱点收|Unpack and tally")
            if u["state"] == "stripped" and stage == Stage.CLOSED:
                return unit(u, "核实还箱回执|Review empty return")
        if plan["claim"]:
            return action("核对点收差异|Resolve discrepancy", "sea-claims", plan["claim"])


def loads(part):
    pieces = Counter()
    for unit_id, count in part.loads.filter(voided="").values_list("unit_id", "packages"):
        pieces[unit_id] += count
    units = []
    rows = (
        part.booking.units.filter(Q(part=part) | Q(pk__in=pieces))
        .exclude(state="void")
        .prefetch_related("events")
        .order_by("code")
    )
    for u in rows:
        events = {
            e.stage: e
            for e in u.events.all()
            if e.stage in ("aboard", "landed", "out", "custody", "stripped", "returned")
        }
        out = events.get("out")
        waiting = bool(out and out.detail.get("controlled") and "custody" not in events)
        units.append(
            dict(
                id=u.pk,
                code=u.code,
                equipment=u.equipment,
                state=u.state,
                status=pair(STATUS[u.state]),
                pieces=pieces[u.pk],
                awaiting=waiting,
                events=[dict(at=e.at, stage=e.stage) for e in events.values()],
            )
        )
    return units


def facts(job):
    if not job.consol_id or job.mode not in ("ocean", "river", "multimodal"):
        return None
    part = (
        SeaPart.objects.filter(
            workspace_id=job.workspace_id,
            shipment=job,
            active=True,
            booking__consol_id=job.consol_id,
        )
        .select_related("booking__consol")
        .first()
    )
    if not part:
        return None
    booking = part.booking
    units = loads(part)
    papers = []
    for b in booking.bills.filter(Q(part=None) | Q(part=part)).order_by("pk"):
        papers.append(
            dict(
                id=b.pk,
                reference=b.reference,
                master=b.part_id is None,
                state=b.state,
                status=pair(BILLS[b.state]),
                expires=b.valid_until if b.state == "released" else None,
            )
        )
    claim = (
        SeaClaim.objects.filter(item__part=part, state="open")
        .values("id", "number")
        .order_by("pk")
        .first()
    )
    packed = sum(u["pieces"] for u in units)
    result = dict(
        id=booking.pk,
        number=booking.number,
        state=booking.state,
        status=pair(BOOKING[booking.state]),
        service=booking.service,
        kind=pair(SERVICE[booking.service]),
        partner=booking.partner_space,
        review=booking.state == "confirmed" and changed(booking),
        reference=booking.carrier_ref,
        calls=dict(booking.voyage_events.values_list("stage", "at")),
        units=units,
        packed=packed,
        papers=papers,
        claim=claim,
        zone=timezone.get_current_timezone_name(),
    )
    result["next"] = handover(job, result, packed and packed == job.packages, next_step(job))
    return result

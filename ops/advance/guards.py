# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Freeze exactly the records reviewed and check them again before handover."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone

from ..access import Conflict
from ..boards.freight import canonical_digest, ensure
from ..entries.validation import attrs
from ..freight import active
from ..localization import message as localized
from ..models import Stage
from .catalog import applicable
from .models import AdvancePolicy
from .reconciliation import bill, jobs, source

RANK = {"load": 1, "depart": 2, "arrive": 3}
STAGE = {
    Stage.LOADED: "load",
    Stage.DEPARTED: "depart",
    Stage.ARRIVED: "arrive",
    Stage.RELEASED: "arrive",
    Stage.DELIVERED: "arrive",
    Stage.CLOSED: "arrive",
}
HEADER = "filer identifier reference office packages gross".split()
BILL = "filer identifier reference link_key shipper_address consignee_address party".split()
GOODS = "goods category country hs_code packages package_type weight volume".split()


def local(x, policy):
    if isinstance(x, datetime):
        return x.astimezone(ZoneInfo(policy.zone)).date()
    return x


def deadline(c, p, scheduled):
    ensure(
        p.state == "active" and AdvancePolicy.objects.filter(applicable(c), pk=p.pk).exists(),
        "报送规则与当前起讫地或方式不符。",
    )
    ensure(p.valid_from <= local(scheduled, p) <= p.valid_until, "办理节点不在规则适用期。")
    return scheduled.astimezone(UTC) - timedelta(minutes=p.lead)


def flights(c):
    if c.mode != "air":
        return []
    from ..air.models import Hop

    legs = (
        Hop.objects.filter(active=True, booking__file__consol=c)
        .exclude(booking__state__in=("cancelled", "rejected"))
        .select_related("flight", "booking")
        .order_by("booking_id", "sequence")
    )
    return [
        dict(
            reservation=h.booking.number,
            review=h.booking.review,
            state="cancelled" if h.flight.state == "cancelled" else "operating",
            **attrs(h.flight, "code carrier origin destination depart arrive".split()),
        )
        for h in legs
    ]


def snapshot(r):
    c, p = r.consol, r.policy
    ensure(r.cutoff == deadline(c, p, r.scheduled), "办理期限已变化。")
    entries = jobs(c)
    ensure(
        sum(j.packages for j in entries) == r.packages
        and sum(j.weight for j in entries) == r.gross,
        "主单件重和分票合计不符。",
    )
    houses = {h.shipment_id: h for h in r.houses.all()}
    ensure(set(houses) == {j.pk for j in entries}, "请按最新主分单资料核对全票。")
    ensure(
        [v["expected"] for v in r.proposal.get("rows", [])] == [source(j, c) for j in entries],
        "分票资料变动，请重新匹配。",
    )
    parts = []
    for j in entries:
        h = houses[j.pk]
        if p.reporting == "combined" or j.direct:
            ensure(
                (h.identifier, h.filer) == (r.identifier, r.filer),
                "合并或直单报送责任已改变，请重新核对分票。",
            )
        goods = [attrs(g, GOODS) for g in sorted(active(j.cargo_lines.all()), key=lambda g: g.pk)]
        ensure(
            not p.require_hs or (goods and all(x["hs_code"] for x in goods)), "请逐项核实商品编号。"
        )
        parts.append(
            dict(
                shipment=j.pk,
                bill=bill(j, c),
                direct=j.direct,
                **attrs(
                    j,
                    "origin destination shipper consignee category packages weight volume goods".split(),
                ),
                **attrs(h, BILL),
                items=goods,
            )
        )
    legs = flights(c)
    ensure(all(not x["review"] and x["state"] != "cancelled" for x in legs), "航空订舱需要核实。")
    return dict(
        policy=attrs(
            p, "code edition jurisdiction scheme flow authority stage zone reporting lead".split()
        ),
        master=attrs(c, "mode carrier origin destination vessel voyage etd eta mbl".split()),
        header=dict(
            **attrs(r, HEADER),
            scheduled=r.scheduled.astimezone(UTC).isoformat(),
            deadline=r.cutoff.astimezone(UTC).isoformat(),
        ),
        legs=legs,
        houses=parts,
        correction=r.correction,
        reconciliation=r.proposal,
    )


def current(r):
    v = r.versions.first()
    if not v or v.edition != r.edition or v.digest != canonical_digest(snapshot(r)):
        raise Conflict(localized("{0} · 舱单与当前基础不符，请办理更正。", r.number))
    return v


def reporting_requirements(c, point, at):
    level = RANK[point]
    stages = [k for k, v in RANK.items() if v <= level]
    return stages, {
        x.pk: x
        for x in AdvancePolicy.objects.filter(
            applicable(c),
            workspace_id=c.workspace_id,
            mandatory=True,
            state="active",
            stage__in=stages,
        )
        if local(at, x) >= x.valid_from
    }


def guard(job, point, at=None, checked=None):
    at = at or timezone.now()
    c = job.consol
    ensure(
        not job.report_houses.exclude(report__state="void").exclude(report__consol=c).exists(),
        "单票与原舱单关联已改变，请核实。",
    )
    if not c or (checked is not None and c.pk in checked):
        return
    stages, required = reporting_requirements(c, point, at)
    for r in (
        c.advance_reports.exclude(state="void")
        .filter(policy__stage__in=stages)
        .select_related("policy", "consol")
    ):
        ensure(
            r.state == "completed" and r.permitted_at,
            localized("{0} · 尚缺完整预报回执及独立核实。", r.number),
        )
        permitted = (
            r.permitted_at if isinstance(at, datetime) else timezone.localdate(r.permitted_at)
        )
        ensure(permitted <= at, localized("{0} · 实际作业早于已核实的允许时间。", r.number))
        if point == r.policy.stage:
            ensure(
                r.policy.valid_from <= local(at, r.policy) <= r.policy.valid_until,
                "请核实实际办理日期对应规则。",
            )
        current(r)
        required.pop(r.policy_id, None)
    ensure(
        not required,
        localized(
            "请核实强制舱单规则和应办回执。{0}", "、".join(p.code for p in required.values())
        ),
    )
    if checked is not None:
        checked.add(c.pk)


def guard_step(job, target, day=None):
    if target == Stage.CANCELLED:
        ensure(
            not job.report_houses.exclude(report__state="void").exists(), "请核实关联舱单后再取消。"
        )
    elif target in STAGE:
        guard(job, STAGE[target], day)

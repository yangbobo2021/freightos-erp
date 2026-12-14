# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Physical proof from the origin operator, separate from the partner manifest."""

from django.utils import timezone

from .. import operator_hooks
from ..access import record_event, revise
from ..advance.guards import guard as advance
from ..boards.duties import resolve_action
from ..boards.forms import choice, instant, lines, proof, text
from ..boards.freight import ensure
from ..commitments import reserved
from ..controls.service import guard
from ..freight import verify_cargo
from ..localization import message as localized
from ..models import Stage
from ..movement import REVIEWED, Direction
from ..quantities import FIELDS, Amount
from .advice import original
from .loads import active, event, load, validate_total
from .planning import current
from .service import DEVIATION, changed, detach, path


def awaiting(r):
    return r.partner_space and r.state == "confirmed" and r.units.filter(state="advised").exists()


def unstarted(r):
    return awaiting(r) and not r.units.exclude(state="advised").exists()


def unit_amount(unit):
    freight = load(unit)
    return Amount(freight.pieces, freight.weight, freight.volume)


def actual_fields(r):
    candidates = {str(u.pk): u for u in r.units.filter(state="advised").order_by("id")}
    return [
        text("vessel", "实际船名|Vessel", 100, default=r.consol.vessel),
        text("voyage", "实际航次|Voyage", 40, default=r.consol.voyage),
        text("station", "起运场站|Origin facility", 120),
        instant("at", "实际装船|Loaded on board"),
        proof("代理或承运人装船凭据|Agent or carrier loading receipt"),
        instant("ready", "上游交货或封装时间|Earlier packing or handover", False),
        text("ready_ref", "上游交货或封装凭据|Earlier receipt", 300, False),
        lines(
            "units",
            "实装核对|Check loaded units",
            [
                choice(
                    "unit",
                    "装载单元|Unit",
                    {k: f"{u.code} · {u.equipment}" for k, u in candidates.items()},
                ),
                text("seal", "封志|Seal", 40, False),
                *FIELDS,
            ],
            hi=300,
            default=[
                dict(unit=k, seal=u.seal, **unit_amount(u).payload()) for k, u in candidates.items()
            ],
            hint="已按清单预填，仅保留同一装船凭据、相同时刻的行。|Manifest values shown. Keep only units covered by this evidence at this time.",
        ),
    ]


def verify_job(ws, j, at, checked):
    ensure(j.stage == Stage.BOOKED, "请先在单票确认订舱。")
    ensure(
        j.milestones.filter(stage=Stage.BOOKED, occurred_on__lte=timezone.localdate(at)).exists(),
        "上游交接发生在订舱确认日之前，请核实。",
    )
    ensure(not reserved(ws, j), "请先复核发运批次。")
    advance(j, "load", at, checked)
    guard(j, day=timezone.localdate(at))
    from ..dossiers.declaration import checkpoint

    checkpoint(j, at, depart=True)
    operator_hooks.customs_release(j, "export", at)
    verify_cargo(j)
    validate_total(j)


def onboard(board, r, d):
    from ..liner.space import forwarding_guard

    forwarding_guard(r, "board")
    o = original(r)
    ensure(not o.withdrawn and not changed(r), "请先核实代理最新回执。")
    ensure(
        (r.consol.vessel, r.consol.voyage) == (d["vessel"], d["voyage"]),
        "船名航次变化，请先核对船期。",
    )
    ensure(o.at <= d["at"] <= timezone.now(), "装船时间不能早于订舱确认或晚于当前时间。")
    ensure(bool(d["ready"]) == bool(d["ready_ref"]), "交货或封装时间和凭据须一并提供。")
    ensure(r.consol.direction == Direction.IMPORT or d["ready"], "请核对上游封装或交接凭据。")
    if d["ready"]:
        ensure(o.at <= d["ready"] <= d["at"], "核对上游交接与实际装船的先后关系。")
    checked = set()
    jobs = set()
    candidates = {str(u.pk): u for u in r.units.filter(state="advised")}
    for row in d["units"]:
        u = candidates.pop(row["unit"], None)
        ensure(u and u.advised_equipment, "同一装载单元不能重复登记。")
        ensure(
            u.seal == row["seal"] and unit_amount(u) == Amount.of(row),
            localized("{0} 的箱封或件重体积与清单不符。", u.code),
        )
        for item in active(u):
            j = item.part.shipment
            if item.line and item.line.category in REVIEWED:
                ensure(item.line.clearance_ref, "特殊货物明细需要核实凭据。")
            if j.pk not in jobs:
                from ..carriage.guards import first_handover

                first_handover(j, d["ready"] or d["at"])
                verify_job(board.ws, j, d["at"], checked)
                jobs.add(j.pk)
        if d["ready"]:
            event(board, u, "origin", d["ready"], d["ready_ref"], d["station"], source=o.pk)
        event(
            board,
            u,
            "aboard",
            d["at"],
            d["evidence"],
            d["station"],
            source=o.pk,
            seal=u.seal,
            vessel=d["vessel"],
            voyage=d["voyage"],
            amount=unit_amount(u).payload(),
        )
        revise(u, state="aboard")
    record_event(
        board.req, o, "onboard", r.number, units=d["units"], proof=d["evidence"], at=d["at"]
    )


def withdraw(board, r, reason):
    from ..liner.space import forwarding_guard

    forwarding_guard(r, "cancel")
    o = original(r)
    ensure(not r.bills.exclude(state="void").exists(), "请先处理运输单据。")
    ensure(
        not r.consol.advance_reports.exclude(state="void").exists(), "请先处理关联的预申报资料。"
    )
    ensure(
        not r.consol.shipments.filter(
            tasks__completed_at=None, tasks__source__startswith=f"sailing-{r.consol_id}-"
        ).exists(),
        "请先处理关联船期变化。",
    )
    parts = current(r)
    for item in parts:
        j = item.shipment
        ensure(j.stage in (Stage.DRAFT, Stage.BOOKED), "单票已作业，不能直接撤销预报。")
        operator_hooks.shipment(j, dict(consol=None, booking=item.previous_ref))
    previous = {row["unit"]: row["prior_seal"] for row in o.rows}
    for u in r.units.select_related("container"):
        ensure(not u.assessments.exclude(state="void").exists(), "请先撤销用箱费用核对。")
        if box := u.container:
            operator_hooks.container(board.ws, box)
            revise(box, returned=u.created_box, seal=previous[u.pk])
            record_event(
                board.req, box, "unassign", box.code, reason=reason, reference=r.service_ref
            )
        for line in active(u):
            revise(line, voided=reason)
        revise(u, state="void")
        record_event(board.req, u, "void", u.code, reason=reason)
    for part in parts:
        detach(board.req, part, reason)
    record_event(board.req, r.consol, "withdraw_advice", master=r.consol.mbl, evidence=reason)
    revise(r.consol, mbl="")
    revise(o, withdrawn=reason)
    revise(r, state="cancelled")
    resolve_action(board.req, path(r), DEVIATION, reason)

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A booking receipt, a sealed box and an actual vessel call are different evidence."""

from dataclasses import dataclass

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import Conflict, record_event, require
from ..boards.base import external, label, note, option, stamp, suggestions, table
from ..boards.duties import request_action
from ..boards.forms import choice, instant, location, proof, text, validate
from ..boards.freight import canonical_digest, ensure
from ..localization import message as localized
from ..models import Stage
from ..movement import next_step, reached
from ..planning import seal, unseal
from .loads import last, live_units, validate_total
from .models import VoyageEvent
from .service import changed

NAMES = {
    Stage.BOOKED: "订舱或预报|Booking or pre-alert",
    Stage.LOADED: "装载|Loading",
    Stage.DEPARTED: "实际开航|Actual departure",
    Stage.ARRIVED: "实际到港|Actual arrival",
}
EARLY = (Stage.BOOKED, Stage.LOADED)
VOYAGE = (Stage.DEPARTED, Stage.ARRIVED)
CALL_MODES = ("ocean", "river")
PROOF_ONLY = ("received", "closed")
STOPS = {
    Stage.CLEARED: "核实清关凭证|Check customs clearance",
    Stage.RELEASED: "目的地放行|Destination release",
    Stage.DELIVERED: "提货及签收|Collect and deliver",
    Stage.CLOSED: "核对结案|Review closeout",
}
PURPOSE = "sea-progress"


@dataclass(frozen=True)
class Move:
    job: object
    stage: str
    at: object
    evidence: str
    refs: list

    def identity(self):
        return self.job.pk, self.job.version, self.stage, self.at, self.evidence, self.refs


def parts(r):
    return list(r.parts.filter(active=True).select_related("shipment__consol").order_by("pk"))


def confirmation(r):
    if r.partner_space:
        from .advice import original

        a = original(r)
        return a.at, a.confirmation
    source = (
        r.requests.filter(reply="accept")
        .exclude(kind="cancel")
        .exclude(submitted_via="verified")
        .order_by("seq")
        .first()
    )
    ensure(source and source.reply_time, "缺少承运人接受的凭据。")
    return source.reply_time, source.response


def next_action(job):
    following = next_step(job)
    if following:
        return label((NAMES | STOPS)[following])
    return label("已结束|Finished")


def eligible(r):
    return r.state == "confirmed" and any(next_step(p.shipment) in EARLY for p in parts(r))


def choices(board, r):
    from ..transport import stage_roles

    options = {"all": "全部可登记的单票|All eligible jobs"}
    for p in parts(r):
        j = p.shipment
        stage = next_step(j)
        if stage in EARLY and board.req.member.role in stage_roles(stage):
            options[str(p.pk)] = f"{j.number} · {j.hbl or r.consol.mbl} · {j.customer_name}"
    return [choice("part", "范围|Scope", options, default="all")]


def allows(r, stage):
    if stage not in VOYAGE or r.consol.mode not in CALL_MODES:
        return False
    live = r.state == "moving" or (stage == Stage.DEPARTED and r.state == "confirmed")
    return (live or r.state in PROOF_ONLY) and not r.voyage_events.filter(stage=stage).exists()


def can_post(r):
    return r.state in ("confirmed", "moving") or (
        r.state in PROOF_ONLY and any(allows(r, stage) for stage in VOYAGE)
    )


def movement_fields(r, stage):
    c = r.consol
    origin = stage == Stage.DEPARTED
    return [
        text("vessel", "船名|Vessel", 100, default=c.vessel),
        text("voyage", "航次|Voyage", 40, default=c.voyage),
        location("port", "实际地点|Actual port", default=c.origin if origin else c.destination),
        instant("at", "实际开航时间|Actual departure" if origin else "实际到港时间|Actual arrival"),
        text("source", "回执来源|Reporting party", 150, default=c.carrier),
        proof("承运人或港口凭据|Carrier or port evidence"),
    ]


def preparation(r, selected, role, records):
    from ..transport import stage_roles

    updates = []
    skipped = []
    booked, proof = confirmation(r)
    for p in records:
        if selected != "all" and str(p.pk) != selected:
            continue
        j = p.shipment
        stage = next_step(j)
        if stage not in EARLY:
            skipped.append((j, (NAMES | STOPS).get(stage, "已处理|Processed")))
        elif role not in stage_roles(stage):
            skipped.append((j, "需要其他岗位核对|Another role required"))
        elif stage == Stage.BOOKED:
            updates.append(Move(j, stage, booked, proof, [r.carrier_ref]))
        else:
            try:
                units = validate_total(j).order_by("pk")
                events = [
                    last(u, "origin" if u.advised_equipment else "sealed")
                    if u.state in ("sealed", "gated", "aboard")
                    else None
                    for u in units
                ]
            except ValidationError:
                events = []
            if not events or not all(events):
                skipped.append((j, "请核对全部装载与箱封|Check all contents and seals"))
                continue
            current = max(events, key=lambda e: e.at)
            updates.append(
                Move(
                    j,
                    stage,
                    current.at,
                    current.evidence,
                    [(e.unit.code, e.pk, e.at, e.evidence) for e in events],
                )
            )
    return updates, skipped


def movement(r, d, stage, records):
    c = r.consol
    departure = stage == Stage.DEPARTED
    ensure(
        all(d[k] == getattr(c, k) for k in ("vessel", "voyage")), "请核对船名、航次及最新改配记录。"
    )
    ensure(d["port"] == (c.origin if departure else c.destination), "实际地点与本批起讫地不一致。")
    at = d["at"]
    ensure(at <= timezone.now(), "实际动态不能在未来。")
    units = list(live_units(r).order_by("pk"))
    ensure(units, "没有登记装载单元。")
    other = r.voyage_events.filter(stage=Stage.ARRIVED if departure else Stage.DEPARTED).first()
    if other:
        ensure(at < other.at if departure else other.at < at, "到港须晚于实际开航。")
    for u in units:
        on = last(u, "aboard")
        off = last(u, "landed")
        ensure(on and on.at <= at, localized("{0} 尚无装船记录，或本次时刻早于装船。", u.code))
        if off:
            ensure(at <= off.at, localized("{0} 本次时刻晚于已有卸船记录。", u.code))
    updates = []
    done = []
    for p in records:
        j = p.shipment
        if reached(j, stage):
            ensure(
                j.milestones.filter(stage=stage, occurred_on=timezone.localdate(at)).exists(),
                localized("{0} 已登记的节点日期与回执不同。", j.number),
            )
            done.append((j, "已记录同日节点|Already recorded on this date"))
            continue
        ensure(next_step(j) == stage, localized("{0} 尚未完成前序节点，请先核实。", j.number))
        updates.append(Move(j, stage, at, d["evidence"], [d["port"], d["source"]]))
    return updates, done


def derive(board, r, stage, d):
    from ..transport import stage_roles

    records = parts(r)
    proof_only = r.state in PROOF_ONLY
    ensure(
        records and (r.state in ("confirmed", "moving") or (stage and proof_only)),
        "订舱尚未生效或已完成。",
    )
    if r.state == "confirmed":
        ensure(not changed(r), "请先核实最新船期与回执。")
    role = board.req.member.role
    if stage:
        require(board.req, stage_roles(stage))
        ensure(allows(r, stage), "此船舶事件不可重复登记。")
        moves, left = movement(r, d, stage, records)
        if proof_only:
            ensure(not moves, "订舱尚未生效或已完成。")
    else:
        moves, left = preparation(r, d["part"], role, records)
    signature = canonical_digest(
        r.version,
        r.consol.version,
        role,
        board.ws.time_zone,
        [m.identity() for m in moves],
        [(j.pk, j.version, reason) for j, reason in left],
        list(r.units.order_by("pk").values_list("pk", "version")),
        list(r.bills.order_by("pk").values_list("pk", "version")),
        list(r.voyage_events.order_by("pk").values_list("pk", "version")),
    )
    return moves, left, signature


def preview(board, r, d, stage=""):
    moves, left, signature = derive(board, r, stage, d)
    n = len(moves)
    sections = []
    if stage:
        sections.append(
            table(
                NAMES[stage],
                [
                    "船名|Vessel",
                    "航次|Voyage",
                    "地点|Port",
                    "时刻|Actual",
                    "来源|Source",
                    "凭据|Evidence",
                ],
                [[d["vessel"], d["voyage"], d["port"], stamp(d["at"]), d["source"], d["evidence"]]],
            )
        )
    if moves:
        sections.append(
            table(
                "拟登记单票|Proposed milestones",
                [
                    "单票|Shipment",
                    "分单|House",
                    "客户|Customer",
                    "节点|Stage",
                    "日期|Date",
                    "凭据|Evidence",
                ],
                [
                    [
                        external(m.job, "shipments"),
                        m.job.hbl,
                        m.job.customer_name,
                        label(NAMES[m.stage]),
                        str(timezone.localdate(m.at)),
                        m.evidence,
                    ]
                    for m in moves
                ],
            )
        )
    if left:
        sections.append(
            table(
                "本次保留现状|Unchanged",
                ["单票|Shipment", "下一步或原因|Reason or next step"],
                [[external(j, "shipments"), label(reason)] for j, reason in left],
            )
        )
    post = bool(stage or moves)
    token = seal(board, r, PURPOSE, [stage, board.req.data, signature])
    if stage and not moves:
        caption = [f"{r.number} · 仅补实船回执", f"{r.number} · Add vessel evidence only"]
        reason = "全部单票已有同日节点。保留原进度与凭据。|All shipments already have a milestone on this date. Their records and evidence stay unchanged."
    elif moves:
        caption = [f"{r.number} · 更新 {n} 票", f"{r.number} · Update {n} jobs"]
        reason = "复核时将逐票检查前置条件。任一失败，全部保持原状。|All shipments must pass final checks. Failure rolls back the entire posting."
    else:
        caption = "当前无可登记节点|Nothing to post"
        reason = "请查看单票待办。|Check the pending work below."
    result = option(
        caption,
        reason,
        {"snapshot": token} if post else {},
        sections,
    )
    notices = (
        [
            note(
                "到港与卸船、清关及放货分别登记。|Discharge, customs and cargo release are separate from arrival."
            )
        ]
        if stage == Stage.ARRIVED
        else []
    )
    return suggestions(
        "post-progress" if post else "",
        [result],
        "按当前工作空间的实际日期核对。未提交前不更新业务记录。|Check dates in the workspace time zone. No changes until confirmation.",
        notices,
    )


def apply(board, r, data):
    stage, inputs, expected = unseal(board, r, PURPOSE, data["snapshot"])
    fields = movement_fields(r, stage) if stage else choices(board, r)
    d = validate(fields, board.req, r, inputs)
    moves, left, signature = derive(board, r, stage, d)
    if expected != signature:
        raise Conflict("本批单票、实装或提单记录已变化，请重新核对。")
    post(board, r, stage, d, moves, left, data["evidence"])


def post(board, r, stage, d, moves, left, review):
    """Only after revalidating a reviewed plan under the office write lock."""
    from ..transport import record_stage

    event = None
    tasks = []
    if stage:
        event = board.add(
            VoyageEvent,
            booking=r,
            stage=stage,
            actor=board.req.member,
            shipments=sorted([m.job.pk for m in moves] + [j.pk for j, _ in left]),
            **d,
        )
        record_event(
            board.req,
            event,
            "voyage",
            r.number,
            stage=stage,
            at=event.at,
            source=event.source,
            reference=event.evidence,
            evidence=review,
        )
        if stage == Stage.ARRIVED and r.state not in PROOF_ONLY:
            for unit in live_units(r).filter(state="aboard"):
                task = request_action(
                    board.req,
                    f"/work/sea-units/{unit.pk}",
                    "discharge",
                    f"核对卸船回执 · {unit.code}",
                    r.number,
                    urgent=False,
                )
                tasks.append(task.pk)
    for m in moves:
        try:
            milestone = record_stage(
                board.req, m.job, m.stage, timezone.localdate(m.at), f"{r.number} · {m.evidence}"
            )
        except ValidationError as error:
            raise ValidationError({m.job.number: error.detail}) from error
        record_event(
            board.req,
            milestone,
            "ocean_progress",
            m.job.number,
            stage=m.stage,
            booking=r.pk,
            at=m.at,
            links=m.refs,
            evidence=review,
        )
    return event, tasks


def history(r):
    entries = list(r.voyage_events.select_related("actor__user").order_by("at"))
    if not entries:
        return None
    return table(
        "实船动态|Actual sailing",
        [
            "事件|Event",
            "港口|Port",
            "实际时间|Actual",
            "船名航次|Voyage",
            "来源|Source",
            "凭据|Evidence",
            "操作|User",
        ],
        [
            [
                label(NAMES[e.stage]),
                e.port,
                stamp(e.at),
                e.vessel + " · " + e.voyage,
                e.source,
                e.evidence,
                e.actor.user.username,
            ]
            for e in entries
        ],
    )

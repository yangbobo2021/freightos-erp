# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Tally and proof-of-handover checks across line and forwarder perspectives."""

import re

from django.utils import timezone

from ..access import LEADS, revise
from ..boards.base import Board, command, label, link, stamp, table
from ..boards.duties import request_action, resolve_action
from ..boards.forms import area, choice, code, count, instant, proof, text
from ..boards.freight import ensure
from ..models import Role
from ..sea.loads import box_code, last, live_units
from . import space
from .capacity import PORTS
from .models import ACTIVE, Tally
from .schedule import LINE_TEAM

AGENTS = (*LINE_TEAM, Role.WAREHOUSE)
HANDOFF = {"load": "装船|Load", "unload": "卸船|Unload", "delivery": "交接|Handover"}
IDENT = {
    "box": "箱号|Container",
    "vin": "车辆 VIN|Vehicle VIN",
    "serial": "序列号或车架号|Serial or chassis",
    "lot": "批次号|Lot number",
}


def marks(lot):
    return [x["code"] for x in lot.identifiers]


def validate(lot, linked=False):
    ensure(lot.bill and len(lot.identifiers) == lot.quantity, "请先核对主提单号和所有单元标识。")
    if lot.booking_id:
        b = lot.booking
        ensure(
            b.consol.mbl == lot.bill and b.carrier_ref == lot.reference,
            "货代和船代提单或承运确认号不符。",
        )
        if lot.kind == "box":
            ensure(
                set(marks(lot)) == set(live_units(b).values_list("code", flat=True)),
                "箱号与货代装箱不符。",
            )
        if linked:
            ensure(b.state in ("confirmed", "moving", "received"), "货代订舱进度不符。")


def rows(lot):
    return table(
        "理货交接|Tally and handover",
        [
            "事件|Event",
            "港口|Call",
            "时间|Time",
            "实点|Count",
            "受损|Damaged",
            "交接人|Counterparty",
            "差异|Exceptions",
            "处理|Resolution",
            "凭据|Evidence",
        ],
        [
            [
                label(HANDOFF[t.stage]),
                link(t.call, PORTS, "port"),
                stamp(t.at),
                t.counted,
                t.damaged,
                t.receiver,
                t.exceptions,
                t.resolution,
                t.evidence,
            ]
            for t in lot.tallies.select_related("call")
        ],
    )


def pending(lot):
    return lot.tallies.filter(resolution="").exclude(exceptions="")


def eligible(lot):
    return lot.state in ("accepted", "loaded") and lot.destination.state != "sailed"


class Handling(Board):
    def mark_fields(self, r):
        if r.kind == "box":
            options = {"box": IDENT["box"]}
        elif r.kind == "roro":
            options = {k: IDENT[k] for k in ("vin", "serial")}
        else:
            options = {k: IDENT[k] for k in ("lot", "serial")}
        items = marks(r)
        if not items and r.booking_id and r.kind == "box":
            items = list(live_units(r.booking).order_by("pk").values_list("code", flat=True))
        return [
            code(
                "bill",
                "主提单号|Master bill",
                48,
                default=r.bill or (r.booking.consol.mbl if r.booking_id else ""),
            ),
            choice(
                "kind",
                "标识类型|Identifier",
                options,
                default=r.identifiers[0]["kind"] if r.identifiers else next(iter(options)),
            ),
            area(
                "codes",
                "每行一个标识|One ID per line",
                limit=120000,
                required=True,
                default="\n".join(items),
            ),
            proof("单证、实物核对或更正依据|Identification or correction evidence"),
        ]

    @command(
        "mark",
        "核对货物标识|Verify cargo IDs",
        "mark_fields",
        when=eligible,
        help="输入本次全部箱号、序列号或批次号，更正须保留凭据并重核受影响的舱单。|Supply every identifier. Corrections require evidence and manifest review.",
    )
    def identify(self, r, d):
        if r.state == "loaded":
            ensure(self.req.member.role in LEADS, "已装船后更正需主管核实。")
        ids = [s.strip().upper() for s in d["codes"].splitlines() if s.strip()]
        if d["kind"] == "box":
            ids = [box_code(x) for x in ids]
        if d["kind"] == "vin":
            ensure(
                all(re.fullmatch("[A-HJ-NPR-Z0-9]{17}", x) for x in ids),
                "请核对 17 位 VIN，其他标识请选择车架号。",
            )
        ensure(
            len(ids) == r.quantity and len(set(ids)) == len(ids) and all(len(s) <= 80 for s in ids),
            "标识长度应不超过 80，需逐件齐全且不能重复。",
        )
        existing = set(ids)
        for other in (
            r.voyage.lots.filter(state__in=ACTIVE).exclude(pk=r.pk).only("identifiers", "bill")
        ):
            ensure(not existing.intersection(marks(other)), "同航次已有相同的单元标识。")
            ensure(other.bill != d["bill"], "同航次主单号重复，请核对合单或分批依据。")
        old = r.identifiers
        previous = r.bill
        ensure(
            previous == d["bill"] or not r.agency_movements.filter(voided="").exists(),
            "原提单已进入船代收支，请处理原核算凭证。",
        )
        r.bill = d["bill"]
        r.identifiers = [dict(code=x, kind=d["kind"]) for x in ids]
        validate(r)
        revise(r, updated_by=self.req.member)
        space.evidence(
            self,
            r,
            "mark",
            d["evidence"],
            bill=r.bill,
            identifiers=r.identifiers,
            previous=previous,
            old=old,
        )
        revise(r.voyage)

    def tally_fields(self, r):
        return [
            instant("at", "实际交接时间|Actual handover"),
            count("counted", "实点数量|Actual count", 0, 1000000, default=r.quantity),
            count("damaged", "受损数量|Damaged", 0, 1000000, default=0),
            text("receiver", "交接方|Receiving party", 160),
            text("exceptions", "差异和标识凭证|Exception report and affected IDs", 300, False),
            proof("交接凭据|Tally receipt"),
        ]

    @command(
        "load",
        "核对装船|Tally loading",
        "tally_fields",
        when=lambda r: r.state == "accepted",
        roles=AGENTS,
        style="primary",
    )
    def load(self, r, d):
        record(self, r, d, "load", "loaded")

    @command(
        "unload",
        "核对卸船|Tally discharge",
        "tally_fields",
        when=lambda r: r.state == "loaded",
        roles=AGENTS,
        style="primary",
    )
    def unload(self, r, d):
        record(self, r, d, "unload", "unloaded")

    def handover_fields(self, r):
        return [
            *self.tally_fields(r),
            proof("放货授权和查验依据|Delivery and release authority", "authority"),
        ]

    @command(
        "handover",
        "核对交接|Record handover",
        "handover_fields",
        when=lambda r: r.state == "unloaded",
        roles=AGENTS,
        style="primary",
    )
    def handover(self, r, d):
        record(self, r, d, "delivery", "delivered")

    @command(
        "resolve",
        "核销理货差异|Resolve variance",
        [proof("责任、受损处理及差异结论|Liability and resolution")],
        when=lambda r: pending(r).exists(),
        roles=LEADS,
    )
    def decision(self, r, d):
        t = pending(r).get()
        ensure(t.actor_id != self.req.member.pk, "请由另一人复核差异结论。")
        revise(t, decided_by=self.req.member, decided_at=timezone.now(), resolution=d["evidence"])
        resolve_action(self.req, space.link(r), "port-short", d["evidence"])


def confirm_forwarder(r, stage, at):
    if not r.booking_id:
        return
    from ..sea.bill_control import require_papers

    for u in live_units(r.booking):
        when = last(u, {"load": "aboard", "unload": "landed", "delivery": "out"}[stage])
        ensure(when and when.at <= at, "请先核对关联货代的全部实装、卸船或提离事件。")
    if stage == "delivery":
        require_papers(r.booking, kind="unit", at=at)


def record(board, r, d, stage, state):
    at = d["at"]
    call = r.origin if stage == "load" else r.destination
    ensure(not r.recheck, "请先复核班期调整。")
    ensure(not pending(r).exists(), "请先处理未结的理货差异。")
    previous = r.tallies.last()
    ensure(
        at <= timezone.now() and (not previous or at >= previous.at), "请按顺序记录真实交接时间。"
    )
    if stage != "delivery":
        ensure(
            call.state == "operations" and at >= call.operations, "当前挂港尚未开始作业或已经完工。"
        )
        ensure(
            not call.interruptions.filter(start__lte=at, end__gt=at).exists(),
            "交接时刻处于停工区间。",
        )
    if stage == "load":
        ensure(
            at >= r.ready and d["counted"] == r.quantity, "请核对就绪时间，分批或甩载需先变更订舱。"
        )
    validate(r, True)
    confirm_forwarder(r, stage, at)
    ensure(d["damaged"] <= d["counted"], "受损数超过实点数量。")
    ensure(
        (d["counted"] == r.quantity and not d["damaged"]) or d["exceptions"],
        "理货差异或受损须附明细凭证。",
    )
    authority = d.pop("authority", "")
    t = board.add(Tally, call=call, lot=r, stage=stage, actor=board.req.member, **d)
    revise(r, state=state, updated_by=board.req.member)
    revise(r.voyage)
    revise(call)
    space.evidence(
        board, r, stage, d["evidence"], count=t.counted, damaged=t.damaged, authority=authority
    )
    if t.exceptions:
        request_action(
            board.req,
            space.link(r),
            "port-short",
            "核实理货差异 · " + r.number,
            space.path(r),
            owner=board.req.member,
        )

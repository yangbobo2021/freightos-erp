# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Propose only unclaimed subcontracting work, matched to the current consignment."""

from dataclasses import dataclass

from django.utils import timezone

from ..boards.base import group, note, option, stamp, suggestions
from ..boards.forms import pair
from ..boards.freight import MODES, digest, ensure, lane
from ..freight import verify_cargo, verify_legs
from ..models import Leg, Stage
from ..movement import Mode, reached
from ..records import ensure_open
from . import outturn
from .guards import conflict, origin_recorded
from .models import DeliveryVariance

MODAL = {k: MODES[k] for k in (Mode.ROAD, Mode.RAIL, Mode.RIVER, Mode.PARCEL)}
PURPOSE = {
    "first": "上门取货|Collection",
    "main": "干线直运|Direct linehaul",
    "leg": "分段承运|Route leg",
    "last": "末端派送|Final delivery",
}


@dataclass
class Move:
    purpose: str
    leg: Leg | None = None
    variance: DeliveryVariance | None = None

    def fields(self, j):
        if self.leg:
            return dict(
                collect=self.leg.origin,
                deliver=self.leg.destination,
                carrier=self.leg.carrier,
                service=self.leg.service,
                mode=self.leg.mode,
                collect_by=self.leg.depart_at,
                due_at=self.leg.arrive_at,
            )
        if self.purpose == "main":
            c = j.consol
            return dict(
                mode=j.mode,
                collect=j.origin,
                deliver=j.destination,
                carrier=c.carrier if c else "",
                service=c.vessel if c else "",
            )
        return dict(
            mode="road",
            collect=j.destination if self.purpose == "last" else "",
            deliver=j.origin if self.purpose == "first" else "",
        )

    def identity(self, j):
        return digest(
            j.pk,
            j.version,
            self.purpose,
            outturn.marker(self.variance) if self.variance else None,
            [self.leg.pk, self.leg.version] if self.leg else None,
            j.consol_id,
            j.consol.version if j.consol_id else None,
        )

    def suggestion(self, j):
        fields = self.fields(j)
        title = pair(PURPOSE[self.purpose])
        facts = [
            ("单票|Shipment", j.number),
            ("全程|Route", lane(j)),
            ("品名|Goods", j.goods),
            ("件数 · kg|Pieces · kg", f"{j.packages} · {j.weight}"),
        ]
        if self.variance:
            measured = self.variance.contents
            facts[2:] = [
                ("核准交付|Delivery authority", self.variance.number),
                ("交付内容|Delivery contents", measured["goods"]),
                (
                    "核准件数 · kg|Approved pcs · kg",
                    f"{measured['packages']} · {measured['weight']}",
                ),
            ]
        if self.leg:
            title = [t + " " + str(self.leg.sequence) + " · " + lane(self.leg) for t in title]
            facts.extend(
                [
                    ("约定承运人|Carrier", self.leg.carrier),
                    ("预计发运|Departure", stamp(self.leg.depart_at)),
                    ("预计到达|Arrival", stamp(self.leg.arrive_at)),
                ]
            )
        why = {
            "first": "在装载或进口启运前核实到货。|Handover is required before loading or inbound departure.",
            "main": "承运人确认后，可凭真实运单登记主单。|Use the actual waybill to book once the carrier accepts.",
            "leg": "沿用起讫点、运输方式和承运人，核对预约及地址。|Use the agreed leg and carrier. Verify the appointment and addresses.",
            "last": "可提前预约，须在满足交付条件后提货。|Book ahead and collect once the job is released for delivery.",
        }
        return option(
            title,
            why[self.purpose],
            dict(shipment=j.pk, plan=self.identity(j), **fields),
            [group("委托范围|Scope", facts)],
            MODES[fields["mode"]] if self.purpose in ("main", "leg") else "",
        )


def available(j):
    ensure_open(j)
    ensure(
        j.packages and j.goods and j.weight and j.customer.active,
        "请核对客户状态并补齐品名、件数和毛重。",
    )
    verify_cargo(j)
    if j.stage in (Stage.DRAFT, Stage.BOOKED):
        if not conflict(j, "first") and not origin_recorded(j):
            yield Move("first")
    if not reached(j, Stage.ARRIVED):
        legs = list(j.legs.filter(void_reason=""))
        if (
            not legs
            and j.mode in MODAL
            and not reached(j, Stage.DEPARTED)
            and not conflict(j, "main")
        ):
            yield Move("main")
        for leg in legs:
            if leg.mode not in MODAL or leg.departed_at or hasattr(leg, "passage"):
                continue
            if leg.sequence == 1 and reached(j, Stage.DEPARTED):
                continue
            if not conflict(j, "leg", leg):
                yield Move("leg", leg)
    if not reached(j, Stage.DELIVERED) and not conflict(j, "last") and not outturn.investigating(j):
        entry = outturn.case(j)
        if (not entry and not outturn.facts(j)) or (
            entry and entry.state == "approved" and entry.basis == outturn.facts(j)
        ):
            yield Move("last", variance=entry)


def prepare(j):
    options = [m.suggestion(j) for m in available(j)]
    notes = (
        []
        if options
        else [
            note(
                "没有可委托的交接，请检查已安排的作业及分段。|No eligible handovers. Check existing orders and legs.",
                "warning",
            )
        ]
    )
    notes.extend(outturn.notices(j))
    return suggestions(
        "new",
        options,
        "按本票进度列出尚未安排的整票交接。每项单独确认，承运人需另行联系。|Available whole-load handovers. Confirm one at a time and contact the carrier separately.",
        notes,
    )


def create(board, d):
    from .models import CarrierOrder
    from .service import follow

    j = d.pop("shipment")
    key = d.pop("plan")
    move = next((m for m in available(j) if m.identity(j) == key), None)
    ensure(move, "单票、承运人或可委托范围已变化，请重新选择。")
    if move.purpose in ("leg", "main"):
        verify_legs(j)
        fields = move.fields(j)
        ensure(d["mode"] == fields["mode"], "承运方式与单票或分段不符。")
        ensure(
            not fields["carrier"] or d["carrier"].casefold() == fields["carrier"].casefold(),
            "请使用运输计划中的承运人。",
        )
    ensure(d["ready_at"] <= d["collect_by"] < d["due_at"], "请核对取货窗口和交付时限。")
    ensure(d["collect"].casefold() != d["deliver"].casefold(), "提送地点不能相同。")
    if j.ready_on and move.purpose in ("first", "main"):
        ensure(timezone.localdate(d["collect_by"]) >= j.ready_on, "预约取货不得早于备货日。")
    basis = dict(
        number=j.number,
        goods=j.goods,
        packages=j.packages,
        weight=str(j.weight),
        volume=str(j.volume or ""),
        category=j.category,
        version=j.version,
        origin=j.origin,
        destination=j.destination,
        leg=move.leg.sequence if move.leg else None,
        plan=key,
    )
    if move.purpose == "last" and (entry := outturn.ready(j)):
        basis.update(outturn.assignment(entry))
    order = board.add(
        CarrierOrder,
        "CT",
        shipment=j,
        leg=move.leg,
        purpose=move.purpose,
        author=board.req.member,
        basis=basis,
        forecast=d["due_at"],
        **d,
    )
    follow(board, order, "")
    return order

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Only confirmed, reconciled load sheets can become destination pre-alerts."""

import csv
from collections import defaultdict
from dataclasses import dataclass
from io import StringIO

from ..boards.forms import validate
from ..boards.freight import ensure
from ..quantities import Amount
from ..sea import advice, service
from ..sea.bookings import SeaBookings
from ..sea.models import Booking
from . import prealert


def confirmed(c, jobs):
    booking = Booking.objects.filter(
        workspace=c.workspace, consol=c, state__in=["confirmed", "moving", "received"]
    ).first()
    if (
        not booking
        or not booking.carrier_ref
        or not booking.responded_at
        or not service.agreed(booking)
        or service.changed(booking)
    ):
        return None
    expected = {j.pk: j for j in jobs}
    if set(booking.parts.filter(active=True).values_list("shipment_id", flat=True)) != set(
        expected
    ):
        return None
    if len(jobs) > 100 or any(not j.direct and not j.hbl for j in jobs):
        return None
    units = []
    totals = defaultdict(Amount)
    count = 0
    for u in booking.units.exclude(state="void").prefetch_related("contents__part").order_by("pk"):
        if u.state in ("open", "advised") or (booking.service != "loose" and not u.seal):
            return None
        contents = []
        for piece in sorted(u.contents.all(), key=lambda it: it.pk):
            if piece.voided:
                continue
            j = expected.get(piece.part.shipment_id)
            if not j or not piece.part.active or piece.part.booking_id != booking.pk:
                return None
            amount = Amount(piece.packages, piece.weight, piece.volume)
            if booking.service != "loose" and not amount.volume:
                return None
            totals[j.pk] += amount
            contents.append({"job": j.number, **amount.payload()})
            count += 1
        if not contents or count > 300:
            return None
        units.append(
            {"code": u.code, "seal": u.seal, "equipment": u.equipment, "contents": contents}
        )
    if not units or any(totals[j.pk] != Amount(j.packages, j.weight, j.volume) for j in jobs):
        return None
    return {
        "units": units,
        "service": booking.service,
        "at": booking.responded_at.isoformat(),
        "shipper": booking.shipper,
        "consignee": booking.consignee,
        "carrier_ref": booking.carrier_ref,
        "total": sum(totals.values(), Amount()).payload(),
    }


def sheet(x, rows, source):
    output = StringIO(newline="")
    columns = [
        "shipment",
        "customer",
        "hbl",
        "kind",
        "shipper",
        "consignee",
        "goods",
        "category",
        "equipment",
        "quantity",
        "reference",
        "unit",
        "type",
        "seal",
        "pieces",
        "weight",
        "volume",
    ]
    writer = csv.DictWriter(output, columns)
    writer.writeheader()
    mapping = {h["number"]: (r, h) for h, r in zip(x.payload["houses"], rows, strict=True)}
    for u in source["units"]:
        for line in u["contents"]:
            r, h = mapping[line["job"]]
            row = {
                "shipment": r.job.number if r.job else "",
                "customer": r.party.number,
                "kind": "direct" if h["direct"] else "house",
                **{
                    k: h[k]
                    for k in (
                        "hbl",
                        "shipper",
                        "consignee",
                        "goods",
                        "category",
                        "equipment",
                        "quantity",
                    )
                },
                "reference": h.get("reference", ""),
                "unit": u["code"],
                "type": u["equipment"],
                "seal": u["seal"],
                **{k: line[k] for k in ("pieces", "weight", "volume")},
            }
            ensure(
                not any(str(v).lstrip().startswith(("=", "+", "-", "@")) for v in row.values()),
                "生成映射清单前请核对可能按公式解析的文字。",
            )
            writer.writerow(row)
    return output.getvalue()


@dataclass
class SeaPlan:
    board: SeaBookings
    values: dict
    checked: tuple
    action: dict
    facts: str

    def apply(self, x, rows, decision, proof):
        ensure(len(proof) <= 300, "海运预报的核对依据请使用 300 个字符以内。")
        r = advice.save_advice(self.board, self.values, self.checked, proof, office=True)
        by_label = {part.shipment.hbl: part.shipment for part in r.parts.select_related("shipment")}
        decision["created"] = {"id": r.pk, "number": r.number, "orders": []}
        return [by_label[h["hbl"]] for h in x.payload["houses"]]


def prepare(req, x, rows, direction):
    prealert.check(x, rows, direction, "ocean")
    board = SeaBookings(req)
    m = x.payload["master"]
    source = m["ocean"]
    raw = {
        "direction": direction,
        "partner": x.link.sender_agent_id,
        "service_ref": prealert.reference(x),
        "received": x.released.isoformat(),
        "origin": x.payload["lane"]["origin"],
        "destination": x.payload["lane"]["destination"],
        **{k: m[k] for k in ("mbl", "carrier", "vessel", "voyage", "etd", "eta")},
        **{k: source[k] for k in ("shipper", "consignee", "service", "at", "carrier_ref")},
        **source["total"],
        "manifest": sheet(x, rows, source),
        "confirmation": f"{x.number} · {x.digest}",
    }
    d = validate(advice.READ, req, None, raw)
    checked = advice.inspect(board, d)
    _, lines, units, _, facts, overlap, changes = checked
    mapped = {h["hbl"] or m["mbl"]: r for h, r in zip(x.payload["houses"], rows, strict=True)}
    for line in lines:
        r = mapped.get(line.waybill)
        ensure(r and line.client.pk == r.party.pk and line.job == r.job, "清单与本地单票选择不符。")
    action = {
        "mbl": m["mbl"],
        "count": len(units),
        "total": source["total"],
        "etd": m["etd"],
        "eta": m["eta"],
        "warnings": changes,
        "existing": sum(bool(u.container) for u in units),
    }
    return SeaPlan(board, d, checked, action, facts)

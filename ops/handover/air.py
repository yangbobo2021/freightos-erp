# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Project confirmed allocations, never commercial stock or origin staff proof."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from django.utils import timezone

from ..air import assembly, partner, planner
from ..air.common import ACTIVE, CONFIRMED
from ..air.files import AirFiles
from ..air.guards import canonical
from ..air.models import AirBooking, AirFile, Waybill
from ..boards.freight import ensure
from ..models import Consol
from ..quantities import Amount
from . import prealert


def confirmed(c, jobs):
    file = (
        AirFile.objects.filter(workspace=c.workspace, consol=c).exclude(state="cancelled").first()
    )
    if not file:
        return None
    order_of = {j.pk: j.number for j in jobs}
    if set(file.houses.values_list("shipment_id", flat=True)) != set(order_of):
        return None
    orders = (
        file.bookings.filter(state__in=ACTIVE)
        .prefetch_related("loads__house", "hops__flight")
        .order_by("pk")
    )
    batches = []
    assigned = defaultdict(Amount)
    for order in orders:
        if order.state not in CONFIRMED or order.review or not order.confirmation:
            return None
        chain = [h.flight for h in planner.active_hops(order)]
        if not chain or any(f.state != "scheduled" for f in chain):
            return None
        allocations = []
        for part in sorted(order.loads.all(), key=lambda p: p.house_id):
            key = order_of.get(part.house.shipment_id)
            if not key or part.house.file_id != file.pk:
                return None
            assigned[key] += Amount.of(part)
            allocations.append({"job": key, **Amount.of(part).payload()})
        if Amount.total(order.loads.all()) != Amount.of(order):
            return None
        batches.append(
            {
                "batch": order.number,
                "minimum": order.min_transfer,
                "flights": [
                    {
                        k: v
                        for k, v in f.items()
                        if k
                        in (
                            "code",
                            "origin",
                            "destination",
                            "carrier",
                            "aircraft",
                            "depart",
                            "arrive",
                        )
                    }
                    for f in partner.snapshot(chain)
                ],
                "loads": allocations,
            }
        )
    if not batches or any(
        assigned[j.number] != Amount(j.packages, j.weight, j.volume) for j in jobs
    ):
        return None
    if sum(assigned.values(), Amount()) != Amount.of(file):
        return None
    return {"total": Amount.of(file).payload(), "batches": batches}


def decode(f):
    return {
        **f,
        "depart": datetime.fromisoformat(f["depart"]),
        "arrive": datetime.fromisoformat(f["arrive"]),
        "flight": None,
    }


@dataclass
class AirPlan:
    board: AirFiles
    master: dict
    orders: list
    alert: str
    action: dict
    facts: list

    def apply(self, x, rows, decision, proof):
        board = self.board
        partner.record(
            board, list({id(f): f for _, chain, _ in self.orders for f in chain}.values())
        )
        c = assembly.create_master(board, self.master, evidence=proof)
        jobs = prealert.join(board, c, rows, proof)
        total = Amount.from_payload(self.action["total"])
        file = board.open(
            None,
            dict(
                consol=c,
                prealert=self.alert,
                origin_agent=x.link.sender_agent.name,
                destination_agent=board.ws.name,
                product="",
                instructions="",
                **total.data(),
            ),
        )
        local = {h.shipment_id: h.pk for h in file.houses.all()}
        mapping = {r.summary["source"]: local[j.pk] for r, j in zip(rows, jobs, strict=True)}
        bookings = []
        for batch, chain, ref in self.orders:
            allocation = [
                {"house": mapping[part["job"]], **Amount.from_payload(part).data()}
                for part in batch["loads"]
            ]
            order = planner.build(
                board,
                file,
                dict(
                    allocations=allocation,
                    flights=[{"flight": f} for f in chain],
                    snapshot="",
                    min_transfer=batch["minimum"],
                    request_ref=ref,
                    recorded=True,
                    confirmation=f"{self.alert} / {batch['batch']} · {x.digest}",
                ),
                partner=True,
            )
            bookings.append({"id": order.pk, "number": order.number})
        decision["created"] = {"id": file.pk, "number": file.number, "orders": bookings}
        return jobs


def prepare(request, x, rows, direction):
    prealert.check(x, rows, direction, "air")
    master = x.payload["master"]
    data = master["air"]
    code = canonical(master["mbl"])
    board = AirFiles(request)
    w = board.ws
    ensure(
        not Consol.objects.filter(workspace=w, mbl=code).exists()
        and not Waybill.objects.filter(workspace=w, code=code).exists(),
        "当地已有该主单号，请核对原单。",
    )
    alert = prealert.reference(x)
    lane = x.payload["lane"]
    pool = {}
    plans = []
    for i, batch in enumerate(data["batches"], 1):
        ref = alert + "-" + str(i)
        ensure(
            not AirBooking.objects.filter(workspace=w, request_ref=ref).exists(),
            "批次编号已存在，请核对原预报。",
        )
        planned = partner.plan(
            board,
            {
                "prealert": alert,
                "sectors": [decode(s) for s in batch["flights"]],
                "min_transfer": batch["minimum"],
            },
            origin=lane["origin"],
            destination=lane["destination"],
        )
        chain = []
        for f in planned:
            key = (f.code, f.origin, f.depart)
            known = pool.setdefault(key, f)
            ensure(
                partner.snapshot([known]) == partner.snapshot([f]),
                "同次航班的航站、起降或承运人不一致。",
            )
            chain.append(known)
        plans.append((batch, chain, ref))
    earliest = min(act[1][0].depart for act in plans)
    latest = max(act[1][-1].arrive for act in plans)
    first = min((act[1][0] for act in plans), key=lambda f: f.depart)
    etd = timezone.localdate(earliest)
    eta = timezone.localdate(latest)
    notices = []
    for r in rows:
        if not r.job:
            continue
        j = r.job
        if (j.ready_on and j.ready_on > etd) or (
            j.quote_id
            and (
                j.quote.carrier.casefold() != master["carrier"].casefold()
                or (j.quote.timing.get("requested") or "9999-12-31") < eta.isoformat()
            )
        ):
            notices.append(j.number)
    attrs = {
        **lane,
        "direction": direction,
        "mbl": code,
        "carrier": master["carrier"],
        "vessel": first.aircraft or first.carrier,
        "voyage": first.code,
        "etd": etd,
        "eta": eta,
    }
    facts = partner.snapshot(list(pool.values()))
    action = {
        "mbl": code,
        "count": len(plans),
        "total": data["total"],
        "etd": etd.isoformat(),
        "eta": eta.isoformat(),
        "warnings": notices,
        "existing": sum(bool(f.pk) for f in pool.values()),
    }
    return AirPlan(board, attrs, plans, alert, action, facts)

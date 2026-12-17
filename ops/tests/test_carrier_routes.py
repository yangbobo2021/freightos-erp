# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reconcile carrier-issued references and actual events across forwarding modes.

All lanes and references are test inputs. They do not describe published services.
"""

from datetime import datetime

from ops.carriage.models import CarrierOrder
from ops.models import Consol, Leg, Milestone, Task

from .test_carriage import SLUG, CarriageCase
from .test_movement import ROUTES, UNITS

# Two domestic points, foreign destination and two third-country endpoints.
NETWORK = {
    "road": ("CNNNG", "CNCAN", "VNHAN", "THBKK", "MYPKG"),
    "rail": ("CNCQG", "CNXIA", "DEDUI", "DEHAM", "PLWAW"),
    "river": ("CNNKG", "CNSHA", "VNSGN", "NLRTM", "DEDUI"),
    "parcel": ("CNSZX", "CNCAN", "SGSIN", "JPOSA", "AUSYD"),
}


class CarrierRoutes(CarriageCase):
    def prepare(self, mode, direction):
        start, local, other, third, last = NETWORK[mode]
        origin, destination = {
            "domestic": (start, local),
            "import": (other, start),
            "export": (start, other),
            "transit": (other, third),
            "cross_trade": (third, last),
        }[direction]
        job = self.create(
            "shipments",
            dict(
                mode=mode,
                direction=direction,
                customer=self.client_id,
                origin=origin,
                destination=destination,
                equipment=UNITS[mode],
                quantity=1,
                goods="Paper",
                packages=7,
                weight="230.8",
                volume="4",
            ),
        )
        self.j = job["id"]
        self.path = f"shipments/{self.j}"
        return origin, destination

    def test_direct_carriers_reconcile_every_direction_to_documents_and_final_receipts(self):
        self.assertFalse(self.workspace.extensions or self.workspace.retained_extensions)
        expected = []
        for mode in NETWORK:
            for direction in ROUTES:
                with self.subTest(mode=mode, direction=direction):
                    origin, destination = self.prepare(mode, direction)
                    stages = ROUTES[direction].split()
                    code = f"{mode}-{direction}".upper()
                    confirmation, waybill = "C-" + code, "W-" + code
                    reference, run = "R-" + code, "S-" + code
                    house = "" if direction in ("domestic", "import") else "H-" + code
                    order = self.add(SLUG, self.data())
                    self.move(order, "send", 1, person="Traffic")
                    self.move(order, "accept", 2, tracking=confirmation)
                    pending = self.current()
                    self.assertEqual((pending["stage"], pending["consol"]), ("draft", None))
                    self.assertFalse(pending["milestones"])
                    self.pickup(order, 3, 400)
                    params = dict(service="Express", run=run, hbl=house, reference=reference)
                    self.move(order, "book", 3, 400, waybill="", **params)
                    self.assertIsNone(self.current()["consol"])
                    self.move(order, "book", 3, waybill=waybill, **params)
                    job = self.current()
                    self.assertEqual(
                        (job["direct"], job["hbl"], job["booking"], job["stage"]),
                        (not house, house, reference, "booked"),
                    )
                    master = self.call("get", f"consols/{job['consol']}")
                    self.assertEqual(
                        [
                            master[k]
                            for k in (
                                "mode",
                                "direction",
                                "origin",
                                "destination",
                                "carrier",
                                "mbl",
                                "voyage",
                                "vessel",
                            )
                        ],
                        [mode, direction, origin, destination, "Arrow", waybill, run, "Express"],
                    )
                    self.assertEqual(job["itinerary"], ["draft", *stages])
                    for stage in stages[1 : stages.index("departed")]:
                        self.pickup(order, 6, 400)
                        self.advance(stage)
                    self.advance("departed", 400)
                    self.pickup(order)
                    self.pod(order, 7, pieces=2, receipt="Part-" + code)
                    self.assertEqual(self.current()["stage"], "departed")
                    self.assertEqual(self.extra(order)["received"], 2)
                    self.pod(order, 8, 400, pieces=5, receipt=" PART-" + code + " ")
                    self.pod(order, 8, 400, pieces=6, receipt="End-" + code)
                    self.advance("arrived", 400)
                    self.pod(order, 8, pieces=5, receipt="End-" + code)
                    self.assertEqual(self.current()["stage"], "arrived")
                    if direction in ("import", "transit", "cross_trade"):
                        self.advance("delivered", 400)
                    self.advance("closed", 400)
                    for stage in stages[stages.index("arrived") + 1 :]:
                        self.advance(stage)
                    closed = self.current()
                    self.assertEqual(closed["stage"], "closed")
                    self.assertEqual(
                        [
                            (m["stage"], m["evidence"], m["actor_name"], m["occurred_on"])
                            for m in closed["milestones"]
                        ],
                        [
                            (
                                s,
                                {
                                    "booked": "record book",
                                    "departed": "record collect",
                                    "arrived": "record receive",
                                }.get(s, s + " record"),
                                self.owner.username,
                                str(self.day),
                            )
                            for s in stages
                        ],
                    )
                    live = CarrierOrder.objects.get(shipment_id=self.j)
                    self.assertEqual(
                        (
                            live.mode,
                            live.purpose,
                            live.state,
                            live.tracking,
                            live.received,
                            live.received_at,
                        ),
                        (mode, "main", "done", confirmation, 7, datetime.fromisoformat(self.at(8))),
                    )
                    self.assertEqual(
                        list(
                            live.history.filter(action="receive")
                            .order_by("at")
                            .values_list("receipt", "person", "pieces", "at", "actor__user_id")
                        ),
                        [
                            (
                                "PART-" + code,
                                "Receiver",
                                2,
                                datetime.fromisoformat(self.at(7)),
                                self.owner.pk,
                            ),
                            (
                                "END-" + code,
                                "Receiver",
                                5,
                                datetime.fromisoformat(self.at(8)),
                                self.owner.pk,
                            ),
                        ],
                    )
                    expected.append((job["consol"], waybill, mode, direction))
        self.assertEqual(len(expected), 20)
        self.assertCountEqual(
            Consol.objects.values_list("pk", "mbl", "mode", "direction"), expected
        )
        self.assertEqual(
            Milestone.objects.count(), sum(len(v.split()) for v in ROUTES.values()) * 4
        )
        self.assertFalse(Task.objects.filter(completed_at=None).exists())

    def test_three_carriers_handoff_the_same_goods_to_the_next_leg_in_five_directions(self):
        for direction, route in ROUTES.items():
            with self.subTest(direction=direction):
                self.job("multimodal", direction, True, mbl="M-" + direction)
                stages = route.split()
                nodes = ["CNCAN", "CNHGH", "CNNGB", "CNSHA" if direction == "domestic" else "SGSIN"]
                bookings = []
                courier = self.member("dispatch", "relay_" + direction)
                for i, mode in enumerate(("road", "rail", "river")):
                    name = f"{direction}-{mode}"
                    leg = self.create(
                        "legs",
                        dict(
                            shipment=self.j,
                            mode=mode,
                            sequence=i + 1,
                            origin=nodes[i],
                            destination=nodes[i + 1],
                            carrier="Relay " + mode,
                            service="Transfer",
                            reference=name,
                            depart_at=self.at(5 + i * 3),
                            arrive_at=self.at(6 + i * 3),
                        ),
                    )
                    bookings.append((i, mode, leg, name))
                orders = [self.setup_order("leg " + str(i + 1)) for i in range(3)]
                for stage in stages[: stages.index("departed")]:
                    self.advance(stage)
                self.use(courier, self.workspace)
                for i, mode, leg, name in bookings:
                    order = orders[i]
                    start = 6 + i * 3
                    if i:
                        self.pickup(order, start - 2, 400)
                    self.act(
                        order,
                        "collect",
                        dict(at=self.at(start), person="Out", evidence="OUT " + name),
                    )
                    self.move(
                        order,
                        "receive",
                        start + 1,
                        person=f"Receiver {name}",
                        pieces=3,
                        receipt="SUB-" + name,
                    )
                    if i < 2:
                        self.pickup(orders[i + 1], start + 1, 400)
                    self.assertEqual(self.current()["stage"], "departed")
                    self.act(
                        order,
                        "receive",
                        dict(
                            at=self.at(start + 2),
                            person=f"Final {name}",
                            evidence="IN " + name,
                            receipt="END-" + name,
                            pieces=4,
                        ),
                    )
                    row = Leg.objects.get(pk=leg["id"])
                    self.assertEqual(
                        (
                            row.shipment_id,
                            row.sequence,
                            row.mode,
                            row.origin,
                            row.destination,
                            row.reference,
                        ),
                        (self.j, i + 1, mode, nodes[i], nodes[i + 1], name),
                    )
                    self.assertEqual(
                        (
                            row.departed_at,
                            row.arrived_at,
                            row.departed_by.user_id,
                            row.arrived_by.user_id,
                            row.dispatch_evidence,
                            row.arrival_evidence,
                        ),
                        (
                            datetime.fromisoformat(self.at(start)),
                            datetime.fromisoformat(self.at(start + 2)),
                            courier.pk,
                            courier.pk,
                            "OUT " + name,
                            "IN " + name,
                        ),
                    )
                    self.assertEqual(self.current()["stage"], "arrived" if i == 2 else "departed")
                    carrier = CarrierOrder.objects.get(leg=row)
                    self.assertEqual(
                        (carrier.pk, carrier.carrier, row.carrier),
                        (order["id"], "Relay " + mode, "Relay " + mode),
                    )
                    self.assertEqual(
                        (carrier.state, carrier.received, carrier.shipment_id), ("done", 7, self.j)
                    )
                    self.assertEqual(
                        list(
                            carrier.history.filter(action="receive")
                            .order_by("at")
                            .values_list(
                                "receipt", "pieces", "person", "at", "evidence", "actor__user_id"
                            )
                        ),
                        [
                            (
                                "SUB-" + name.upper(),
                                3,
                                "Receiver " + name,
                                datetime.fromisoformat(self.at(start + 1)),
                                "record receive",
                                courier.pk,
                            ),
                            (
                                "END-" + name.upper(),
                                4,
                                "Final " + name,
                                datetime.fromisoformat(self.at(start + 2)),
                                "IN " + name,
                                courier.pk,
                            ),
                        ],
                    )
                self.use(self.owner, self.workspace)
                for stage in stages[stages.index("arrived") + 1 :]:
                    self.advance(stage)
                closed = self.current()
                self.assertEqual([s["stage"] for s in closed["milestones"]], stages)
                self.assertEqual(
                    [
                        (s["evidence"], s["actor_name"])
                        for s in closed["milestones"]
                        if s["stage"] in ("departed", "arrived")
                    ],
                    [
                        ("OUT " + direction + "-road", courier.username),
                        ("IN " + direction + "-river", courier.username),
                    ],
                )
        self.assertEqual(Leg.objects.filter(arrived_at__isnull=False).count(), 15)
        self.assertFalse(Task.objects.filter(completed_at=None).exists())

    def change(self, **fields):
        return self.call("patch", self.path, fields, version=self.current()["version"])

    def test_air_and_ocean_groupage_need_live_house_and_master_references_in_each_direction(self):
        first = self.client_id
        other = self.create("customers", dict(name="Alba"))["id"]
        for mode, origin, local, overseas in (
            ("air", "CNPVG", "CNPEK", "USLAX"),
            ("ocean", "CNSHA", "CNNGB", "NLRTM"),
        ):
            for index, (direction, route) in enumerate(ROUTES.items()):
                with self.subTest(mode=mode, direction=direction):
                    lane = dict(
                        mode=mode,
                        direction=direction,
                        origin=origin,
                        destination=local if direction == "domestic" else overseas,
                    )
                    master = self.create(
                        "consols",
                        dict(
                            **lane,
                            carrier="Relay",
                            vessel="Service",
                            voyage="AF1",
                            etd=str(self.day),
                            eta=str(self.day),
                        ),
                    )
                    base = "AF" if mode == "air" else "OC"
                    mbl = f"M-{base}-{index}"
                    master_path = "consols/" + str(master["id"])
                    data = dict(
                        **lane,
                        equipment=UNITS[mode],
                        quantity=1,
                        packages=2,
                        goods="Cloth",
                        volume="1.2",
                        weight="42.30",
                        consol=master["id"],
                        booking="Pre-" + mbl,
                    )
                    self.call(
                        "post", "shipments", dict(data, customer=first, direct=True, hbl="H"), 400
                    )
                    jobs = [
                        self.create("shipments", dict(data, customer=owner))
                        for owner in [first, other]
                    ]
                    self.assertNotEqual(first, other)
                    self.assertEqual([j["customer"] for j in jobs], [first, other])
                    self.call("post", "shipments", dict(data, customer=other, direct=True), 400)
                    stages = route.split()
                    for j, job in enumerate(jobs):
                        self.path = f"shipments/{job['id']}"
                        for step in stages[: stages.index("departed")]:
                            self.advance(step)
                        before = self.current()
                        self.advance("departed", 400)
                        self.assertEqual(self.current()["milestones"], before["milestones"])
                        house = f"H-{base}-{index}-{j}"
                        if j == 0:
                            self.change(hbl=house)
                            self.advance("departed", 400)
                            self.call("patch", master_path, {"mbl": mbl}, version=master["version"])
                        else:
                            self.change(hbl=house)
                        self.assertEqual(self.advance("departed")["stage"], "departed")
                        self.call(
                            "patch", self.path, {"hbl": "REPLACE"}, 400, self.current()["version"]
                        )
                        self.call(
                            "patch",
                            master_path,
                            {"mbl": "REPLACE"},
                            400,
                            self.call("get", master_path)["version"],
                        )
                        for step in stages[stages.index("departed") + 1 :]:
                            self.advance(step)
                        saved = self.current()
                        self.assertEqual(
                            (
                                saved["customer"],
                                saved["consol"],
                                saved["direct"],
                                saved["hbl"],
                                saved["sailing"]["mbl"],
                                saved["booking"],
                                saved["mode"],
                                saved["direction"],
                                saved["stage"],
                            ),
                            (
                                (first, other)[j],
                                master["id"],
                                False,
                                house,
                                mbl,
                                "Pre-" + mbl,
                                mode,
                                direction,
                                "closed",
                            ),
                        )
                        self.assertEqual([s["stage"] for s in saved["milestones"]], stages)
        self.assertEqual(Consol.objects.count(), 10)
        self.assertEqual(Milestone.objects.filter(stage="closed").count(), 20)

    def test_broken_connections_and_out_of_order_receipts_never_advance_the_file(self):
        self.job("multimodal", "export", True)
        start = dict(
            shipment=self.j,
            mode="road",
            sequence=1,
            carrier="Runner",
            service="out",
            origin="CNCAN",
            destination="CNSZX",
            depart_at=self.at(1),
            arrive_at=self.at(4),
        )
        end = dict(
            start,
            mode="air",
            carrier="Air Service",
            origin="CNSZX",
            destination="SGSIN",
            sequence=2,
            depart_at=self.at(5),
            arrive_at=self.at(7),
        )
        legs = [self.create("legs", d) for d in (start, end)]

        def update(i, **facts):
            leg = legs[i]
            legs[i] = self.call("patch", f"legs/{leg['id']}", facts, version=leg["version"])

        for i, k, v in [
            (0, "origin", "CNHKG"),
            (1, "destination", "CNHKG"),
            (1, "origin", "CNHKG"),
            (1, "mode", "road"),
            (1, "sequence", 3),
            (1, "depart_at", self.at(2)),
        ]:
            update(i, **{k: v})
            self.advance("booked", 400)
            draft = self.current()
            self.assertEqual((draft["stage"], draft["milestones"]), ("draft", []))
            update(i, **{k: (start, end)[i][k]})
        for s in ["booked", "loaded", "cleared", "departed"]:
            self.advance(s)

        def event(i, when, kind, status=200):
            leg = legs[i]
            path = f"legs/{leg['id']}"
            before = self.call("get", path)
            reply = self.call(
                "post",
                path + "/event",
                dict(kind=kind, when=self.at(when), evidence=f"{i}-{kind}"),
                status,
                leg["version"],
            )
            stored = self.call("get", path)
            if status == 200:
                # The receipt is immutable. GET adds the live, permission-specific duty.
                self.assertEqual({k: v for k, v in stored.items() if k != "responsibility"}, reply)
                legs[i] = stored
            else:
                self.assertEqual(stored, before)
                self.assertEqual(stored["version"], leg["version"])

        event(1, 5, "depart", 400)
        event(0, 3, "depart")
        event(0, 4, "depart", 400)
        event(0, 2, "arrive", 400)
        event(0, 4, "arrive")
        event(1, 3, "depart", 400)
        event(1, 5, "depart")
        self.advance("arrived", 400)
        event(1, 26, "arrive")
        self.advance("arrived", 400)
        final_day = datetime.fromisoformat(self.at(26)).date()
        self.assertGreater(final_day, self.day)
        for stage in ["arrived", "delivered", "closed"]:
            r = self.call(
                "post",
                self.path + "/advance",
                dict(
                    stage=stage,
                    occurred_on=str(datetime.fromisoformat(self.at(26)).date()),
                    evidence="verified " + stage,
                ),
                version=self.current()["version"],
            )
            self.assertEqual(r["stage"], stage)
            milestone = Milestone.objects.get(
                workspace=self.workspace, shipment_id=self.j, stage=stage
            )
            self.assertEqual(
                (milestone.occurred_on, milestone.evidence, milestone.actor.user_id),
                (final_day, "verified " + stage, self.owner.pk),
            )
            self.assertEqual(r["milestones"][-1]["occurred_on"], str(final_day))
        for i, (start_hour, end_hour) in enumerate([(3, 4), (5, 26)]):
            actual = Leg.objects.get(pk=legs[i]["id"], shipment_id=self.j)
            self.assertEqual(
                (
                    actual.departed_at,
                    actual.arrived_at,
                    actual.departed_by.user_id,
                    actual.arrived_by.user_id,
                ),
                (
                    datetime.fromisoformat(self.at(start_hour)),
                    datetime.fromisoformat(self.at(end_hour)),
                    self.owner.pk,
                    self.owner.pk,
                ),
            )
        self.assertEqual(
            [r["stage"] for r in self.current()["milestones"]], ROUTES["export"].split()
        )
        self.assertEqual(
            list(
                Leg.objects.order_by("sequence").values_list(
                    "origin", "destination", "dispatch_evidence", "arrival_evidence"
                )
            ),
            [
                ("CNCAN", "CNSZX", "0-depart", "0-arrive"),
                ("CNSZX", "SGSIN", "1-depart", "1-arrive"),
            ],
        )

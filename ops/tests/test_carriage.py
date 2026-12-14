# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import UTC, timedelta

from django.utils import timezone

from ops.carriage.models import CarrierOrder
from ops.models import Leg, Role, Task

from .boards import BoardCase
from .containers import BoxCase
from .test_movement import UNITS
from .test_station import StationCase

SLUG = "carrier-orders"


class CarriageCase(BoardCase):
    def setUp(self):
        super().setUp()
        self.client_id = self.create("customers", {"name": "Raven Foods"})["id"]
        self.hour = timezone.localtime().replace(
            hour=1, minute=0, second=0, microsecond=0
        ) - timedelta(days=2)
        self.day = self.hour.date()

    def at(self, offset):
        return (self.hour + timedelta(hours=offset)).isoformat()

    def job(self, mode="parcel", direction="domestic", master=False, *, mbl="MBL-142", **extra):
        lane = dict(
            mode=mode,
            direction=direction,
            origin="CNCAN",
            destination="CNSHA" if direction == "domestic" else "SGSIN",
        )
        if master:
            c = self.create(
                "consols",
                dict(
                    **lane,
                    carrier="Contractor",
                    vessel="Connect",
                    voyage="C1",
                    mbl=mbl,
                    etd=str(self.day),
                    eta=str(self.day),
                ),
            )
            extra.update(consol=c["id"], booking="booking 7", direct=True)
        j = self.create(
            "shipments",
            dict(
                **lane,
                customer=self.client_id,
                equipment=UNITS[mode],
                quantity=1,
                packages=7,
                weight="45.2",
                goods="Oats",
                **extra,
            ),
        )
        self.j = j["id"]
        self.path = f"shipments/{self.j}"
        return j

    def current(self):
        return self.call("get", self.path)

    def advance(self, stage, code=200):
        return self.call(
            "post",
            self.path + "/advance",
            dict(stage=stage, occurred_on=str(self.day), evidence=stage + " record"),
            code,
            self.current()["version"],
        )

    def choices(self):
        return self.add(SLUG, {"shipment": self.j}, 200, op="prepare")["preview"]["options"]

    def data(self, action="Direct", **extra):
        chosen = next(o for o in self.choices() if action in o["title"][1])
        d = chosen["values"]
        return {
            **d,
            "carrier": d.get("carrier") or "Arrow",
            "service": d.get("service") or "Express",
            "collect": d.get("collect") or "Factory",
            "deliver": d.get("deliver") or "Shop",
            "contact": "Site rep",
            "ready_at": self.at(1),
            "collect_by": self.at(9),
            "due_at": self.at(15),
            **extra,
        }

    def setup_order(self, action="Direct", **extra):
        r = self.add(SLUG, self.data(action, **extra))
        self.move(r, "send", 1, person="EDI team")
        self.move(r, "accept", 2, tracking="E-414")
        return r

    def move(self, r, op, offset, code=200, **facts):
        return self.act(r, op, dict(at=self.at(offset), evidence="record " + op, **facts), code)

    def book(self, r):
        self.move(
            r, "book", 3, service="Express", run="EV-414", waybill="WB-147", reference="REF 9"
        )

    def pickup(self, r, offset=6, code=200):
        return self.move(r, "collect", offset, code, person="Supervisor")

    def pod(self, r, offset=8, code=200, receipt="pod-1", pieces=7):
        return self.move(
            r, "receive", offset, code, pieces=pieces, person="Receiver", receipt=receipt
        )


class CarrierOrders(CarriageCase):
    def test_compare_booking_and_actual_pickup_to_the_same_office_day(self):
        self.job(ready_on=str(self.day))
        # 02:00 Shanghai is the previous evening in UTC.
        target = (self.hour + timedelta(hours=1)).astimezone(UTC)
        order = self.add(SLUG, self.data("Collection", collect_by=target.isoformat()))
        self.move(order, "send", -1, person="Office")
        self.move(order, "accept", 0, tracking="Dispatch")
        self.pickup(order, 1)

    def test_parcel_direct_booking_through_appointment_and_proof(self):
        self.job()
        pickup = self.setup_order("Collection")
        main = self.setup_order()
        final = self.setup_order("Final")
        self.assertFalse(self.choices())
        self.assertEqual(Task.objects.filter(managed=True, completed_at=None).count(), 3)
        hits = self.call("get", "search", dict(q="E-414", section="freight"))
        self.assertEqual({row["path"] for row in hits}, {r["link"] for r in (main, pickup, final)})
        self.assertEqual(
            Task.objects.filter(managed=True, completed_at=None, target_at=self.at(9)).count(), 3
        )
        self.book(main)
        j = self.current()
        self.assertTrue(j["direct"])
        self.assertEqual(j["stage"], "booked")
        self.assertEqual(self.call("get", "consols/" + str(j["consol"]))["mbl"], "WB-147")
        self.advance("loaded", 400)
        self.pickup(pickup, 3)
        self.pod(pickup, 4)
        self.advance("loaded")
        self.advance("departed", 400)
        self.pickup(main, 3, 400)
        self.pickup(main)
        self.assertEqual(self.current()["stage"], "departed")
        self.pickup(final, 7, 400)
        self.advance("arrived", 400)
        self.pod(main)
        self.assertEqual(self.current()["stage"], "arrived")
        self.pickup(final, 7, 400)
        self.pickup(final, 9)
        self.advance("delivered", 400)
        self.pod(final, 10, pieces=2)
        self.assertEqual(self.extra(final)["received"], 2)
        self.pod(final, 11, 400, " POD-1 ", 5)
        self.pod(final, 11, 400, "POD-2", 6)
        self.pod(final, 11, receipt="POD-2", pieces=5)
        self.assertEqual(len(self.view(final)["content"]["prints"]), 2)
        self.assertEqual(self.current()["stage"], "delivered")
        self.assertFalse(Task.objects.filter(managed=True, completed_at=None).exists())
        self.advance("closed")

    def test_import_delivery_requires_release_and_incidents_stop_receipt(self):
        self.job("air", "import", True)
        r = self.setup_order("Final")
        for stage in ("booked", "departed", "arrived"):
            self.advance(stage)
        self.pickup(r, 6, 400)
        self.advance("cleared")
        self.pickup(r)
        self.use(self.member(Role.DISPATCH), self.workspace)
        self.move(r, "issue", 8, incident="refusal")
        self.pod(r, 9, 400)
        self.move(r, "void", 9, 400)
        self.move(r, "recover", 9, 403, forecast=self.at(10))
        self.use(self.member(Role.OPS), self.workspace)
        self.move(r, "recover", 9, 400, forecast=self.at(8))
        self.move(r, "recover", 9, forecast=self.at(12))
        self.pod(r, 11)
        self.assertEqual(self.extra(r)["issues"], 1)
        self.assertEqual(self.current()["stage"], "delivered")

    def test_transfer_road_rail_waterway_preserves_real_sequence(self):
        self.job("multimodal", "cross_trade", True)
        legs = []
        for i, mode in enumerate(("road", "rail", "river")):
            nodes = ["CNCAN", "CNHGH", "CNNGB", "SGSIN"]
            legs.append(
                self.create(
                    "legs",
                    dict(
                        shipment=self.j,
                        mode=mode,
                        sequence=i + 1,
                        origin=nodes[i],
                        destination=nodes[i + 1],
                        carrier="Relay " + mode,
                        service="Transfer",
                        depart_at=self.at(6 + i * 2),
                        arrive_at=self.at(7 + i * 2),
                    ),
                )
            )
        first, rail, river = [self.setup_order("leg " + str(i)) for i in (1, 2, 3)]
        for stage in ("booked", "loaded", "cleared"):
            self.advance(stage)
        self.pickup(first)
        self.pickup(rail, 7, 400)
        self.call(
            "post",
            f"legs/{legs[0]['id']}/event",
            dict(kind="arrive", when=self.at(7), evidence="Receipt"),
            400,
            2,
        )
        self.pod(first, 7)
        self.pickup(rail, 6, 400)
        self.pickup(rail, 8)
        self.pod(rail, 9)
        self.pickup(river, 10)
        self.pod(river, 11)
        self.assertEqual(self.current()["stage"], "arrived")
        self.assertEqual(Leg.objects.filter(arrived_at__isnull=False).count(), 3)
        self.advance("delivered", 400)
        for stage in ("released", "delivered", "closed"):
            self.advance(stage)

    def test_proposals_recheck_scope_rejection_reassignment_and_cancellation(self):
        self.job("road")
        data = self.data()
        self.call("patch", self.path, dict(weight="80"), 200, 1)
        self.add(SLUG, data, 400)
        data = self.data()
        self.add(SLUG, dict(data, mode="rail"), 400)
        self.add(SLUG, dict(data, ready_at=self.at(11)), 400)
        r = self.add(SLUG, data)
        self.add(SLUG, data, 400)
        self.call("patch", self.path, dict(packages=3), 400, self.current()["version"])
        self.advance("cancelled", 400)
        self.move(r, "send", 1, person="Office")
        self.move(r, "decline", 2)
        self.assertFalse(self.view(r)["content"]["prints"])
        second = self.setup_order(carrier="River Lane")
        self.use(self.member(Role.VIEWER), self.workspace)
        self.move(second, "void", 3, 403)
        self.use(self.owner, self.remote)
        self.call("get", second["link"].lstrip("/"), status=404)
        self.add(SLUG, data, 400)
        self.use(self.owner, self.workspace)
        self.move(second, "void", 3)
        self.advance("cancelled")
        self.assertEqual(
            list(CarrierOrder.objects.order_by("pk").values_list("state", flat=True)),
            ["declined", "void"],
        )


class FirstMile:
    def first(self, j, at):
        options = self.add(SLUG, dict(shipment=j["id"]), 200, op="prepare")["preview"]["options"]
        data = next(o["values"] for o in options if "Collection" in o["title"][1])
        r = self.add(
            SLUG,
            dict(
                data,
                carrier="Pick up",
                service="Door",
                collect="Dock 2",
                contact="Clerk",
                ready_at=at(-27),
                collect_by=at(-24),
                due_at=at(-20),
            ),
        )
        self.act(r, "send", dict(at=at(-30), person="Office", evidence="Dispatched"))
        self.act(r, "accept", dict(at=at(-29), tracking="H-11", evidence="Accepted"))
        self.act(r, "collect", dict(at=at(-24), person="Issuer", evidence="Signed"))
        return r

    def receive(self, r, at, pieces):
        self.act(
            r,
            "receive",
            dict(at=at, receipt="pod", person="Handling", evidence="Received", pieces=pieces),
        )


class OriginHandover(FirstMile, BoxCase):
    def test_consolidator_cannot_pack_before_the_first_mile_receipt(self):
        j = self.job()
        b = self.confirmed(j)
        u = self.box(b)
        r = self.first(j, self.when)
        d = self.plan(u)[0]["values"]
        record = dict(d, at=self.when(-21), evidence="CFS")
        self.act(u, "pack", record, 400)
        self.receive(r, self.when(-20), 5)
        self.act(u, "pack", record, 400)
        self.act(u, "pack", dict(record, at=self.when(-19)))


class AirHandover(FirstMile, StationCase):
    def test_external_handler_must_wait_for_collection_at_the_airport(self):
        self.inbound()
        self.review()
        r = self.first(self.jobs[0], self.t)
        self.handle("station", -18, 400)
        self.receive(r, self.t(-18), 12)
        self.handle("station", -19, 400)
        self.handle("station", -17)

    def test_air_acceptance_removes_the_unclaimed_first_mile_option(self):
        self.inbound()
        self.review()
        self.handle("station", -17)
        options = self.add(SLUG, dict(shipment=self.jobs[0]["id"]), 200, op="prepare")["preview"][
            "options"
        ]
        self.assertEqual([o["title"][1] for o in options], ["Final delivery"])


class HandoverKpis(CarriageCase):
    def test_followup_estimates_do_not_reset_original_pickup_or_delivery_promises(self):
        j = self.job()
        first = self.setup_order("Collection")
        main = self.setup_order()
        self.book(main)
        self.pickup(first, 4)
        self.move(first, "issue", 6, incident="delay")
        self.move(first, "recover", 7, forecast=self.at(19))
        self.pod(first, 17)
        self.advance("loaded")
        self.pickup(main, 18)
        self.pod(main, 19, pieces=2)
        r = self.call(
            "get",
            "performance",
            dict(report="carriage", by="due_at", group="carrier", q=j["number"]),
        )
        v = r["current"]["measures"]
        self.assertEqual(r["current"]["count"], 2)
        self.assertEqual(v["jobs"]["value"], "1")
        self.assertEqual(v["partial"]["value"], "1")
        self.assertEqual(v["issues"]["value"], "1")
        self.assertEqual(v["ontime"]["value"], "0.00")
        self.assertEqual(v["ontime"]["n"], 1)
        self.assertEqual(v["appointment"]["value"], "50.00")
        self.assertEqual(v["late_hours"]["value"], "2.00")
        self.assertEqual({x["href"] for x in r["results"]}, {first["link"], main["link"]})
        result = self.call(
            "get", "performance", dict(report="carriage", by="received_at", f_kind="first")
        )
        self.assertEqual(result["results"][0]["number"], first["number"])
        self.assertEqual(result["current"]["count"], 1)

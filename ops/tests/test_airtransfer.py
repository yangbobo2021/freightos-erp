# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal
from unittest.mock import patch

from rest_framework.exceptions import ValidationError

from ops.air.models import AirBooking, AirFile, Flight, Hop, Waybill
from ops.air.planner import capacity
from ops.models import Shipment

from .air import AirCase
from .packets import ArrivalCase


class AirTransferTests(ArrivalCase, AirCase):
    def transfer_source(self):
        self.setup_file()
        self.half = dict(
            house=self.extra(self.file)["houses"][0]["id"], pieces=6, weight="60", volume="0.6"
        )
        return "consol", self.master_row["id"]

    def order(self, flights, ref, part=None):
        return self.book(
            flights,
            ref,
            allocations=[part] if part else self.allocations,
            recorded=True,
            confirmation="private carrier reply",
        )

    def test_split_confirmed_bookings_create_tracking_only_and_reuse_local_service(self):
        # Keep an unrelated air file in the origin office.
        master = self.master()
        self.spec["source"] = master["id"]
        a = self.job(master, "a")
        b = self.job(master, "b", packages=8, weight="96", volume="0.8")
        self.file = self.add(
            "air-files", dict(self.open_data(master), pieces=20, weight=216, volume="2.0")
        )
        source = AirFile.objects.get(pk=self.file["id"])
        amounts = [
            [(5, 50, Decimal("0.5")), (6, 64, Decimal("0.6"))],
            [(7, 70, Decimal("0.7")), (2, 32, Decimal("0.2"))],
        ]

        def order(batch, flights, reference):
            allocations = [
                dict(
                    house=source.houses.get(shipment_id=job["id"]).pk,
                    pieces=pieces,
                    weight=str(kg),
                    volume=str(cbm),
                )
                for job, (pieces, kg, cbm) in zip((a, b), amounts[batch], strict=True)
            ]
            self.book(
                flights,
                reference,
                allocations=allocations[::-1],
                recorded=True,
                confirmation="private carrier reply",
            )

        order(
            0,
            [
                self.flight("PN101", end="NRT", at=5, eta=9),
                self.flight("PN102", start="NRT", at=12, eta=25),
            ],
            "Partial first",
        )
        partial = self.draft()
        self.assertNotIn("air", partial["data"]["master"])
        self.act_on(partial, "discard")
        order(1, [self.flight("PN103", at=28, eta=48)], "Second")
        x = self.publish(self.draft())
        air = x["data"]["master"]["air"]
        self.assertEqual(
            [[f["code"] for f in item["flights"]] for item in air["batches"]],
            [["PN101", "PN102"], ["PN103"]],
        )
        for batch, expected in zip(air["batches"], amounts, strict=True):
            self.assertCountEqual(
                [
                    (r["job"], r["pieces"], Decimal(r["weight"]), Decimal(r["volume"]))
                    for r in batch["loads"]
                ],
                [(a["number"], *expected[0]), (b["number"], *expected[1])],
            )
        for private in [
            "private carrier",
            "Partial first",
            "Mirasol Air",
            "Carrier release",
            "PVG Office",
        ]:
            self.assertNotIn(private, str(x))
        known = self.flight("PN103", at=28, eta=48)
        rows = [self.map_row(), self.map_row(2)]
        p = self.read(x, rows, method="air")
        self.assertEqual(p["transport"]["existing"], 1)
        self.receive(x, p, rows, status=400, method="air")
        result = self.receive(x, p, rows, method="air", checked=True)
        local = AirFile.objects.get(workspace=self.remote)
        self.assertEqual(local.pk, result["arrival"]["created"]["id"])
        self.assertTrue(local.waybill.external)
        self.assertEqual(local.bookings.count(), 2)
        self.assertEqual(
            [
                list(o.hops.order_by("sequence").values_list("flight__code", flat=True))
                for o in local.bookings.order_by("pk")
            ],
            [["PN101", "PN102"], ["PN103"]],
        )
        self.assertEqual(local.origin_agent, "Origin agency")
        self.assertEqual(Flight.objects.filter(workspace=self.remote, inventory=False).count(), 2)
        self.assertEqual(capacity(Flight.objects.get(pk=known["id"])).pieces, 24)
        hops = Hop.objects.filter(booking__file=local).select_related("flight")
        self.assertCountEqual([h.flight.code for h in hops], ["PN101", "PN102", "PN103"])
        for hop in hops:
            self.assertEqual(hop.workspace_id, self.remote.pk)
            self.assertEqual((hop.partner, hop.state), (True, "planned"))
            self.assertEqual((hop.accepted, hop.depart, hop.arrive), (None, None, None))
            self.assertEqual((hop.acceptance, hop.lift, hop.receipt, hop.tallies), ("", "", "", []))
            if hop.flight.code == "PN103":
                self.assertEqual(hop.flight_id, known["id"])
        arrivals = list(Shipment.objects.filter(workspace=self.remote))
        self.assertCountEqual([j.pk for j in arrivals], result["local"])
        self.assertCountEqual(
            [(j.hbl, j.stage) for j in arrivals], [(a["hbl"], "draft"), (b["hbl"], "draft")]
        )
        houses = local.houses.select_related("shipment")
        self.assertCountEqual(
            [(h.shipment.hbl, h.pieces, h.weight, h.volume) for h in houses],
            [(a["hbl"], 12, 120, Decimal("1.2")), (b["hbl"], 8, 96, Decimal("0.8"))],
        )
        for booking, expected in zip(local.bookings.order_by("pk"), amounts, strict=True):
            self.assertCountEqual(
                [
                    (r.house.shipment.hbl, r.pieces, r.weight, r.volume)
                    for r in booking.loads.select_related("house__shipment")
                ],
                [(a["hbl"], *expected[0]), (b["hbl"], *expected[1])],
            )
            self.assertEqual(
                (booking.pieces, booking.weight, booking.volume),
                tuple(sum(items) for items in zip(*expected, strict=True)),
            )
        self.assertFalse(
            AirBooking.objects.filter(
                workspace=self.remote, confirmation__contains="private"
            ).exists()
        )

    def test_preview_rechecks_local_flight_and_rolls_back_an_incomplete_application(self):
        self.order([self.flight("PN201")], "One")
        x = self.publish(self.draft())
        p = self.read(x, method="air")
        self.flight("PN201")
        self.receive(x, p, status=409, method="air", checked=True)
        p = self.read(x, method="air")
        with patch("ops.air.planner.build", side_effect=ValidationError("Policy blocked")):
            self.receive(x, p, status=400, method="air", checked=True)
        self.assertFalse(AirFile.objects.filter(workspace=self.remote).exists())
        self.assertFalse(Shipment.objects.filter(workspace=self.remote).exists())
        self.assertFalse(Waybill.objects.filter(workspace=self.remote).exists())
        self.master(mbl=self.master_row["mbl"])
        self.read(x, method="air", status=400)
        self.receive(x, self.read(x))

    def test_no_air_prealert_from_unconfirmed_or_changed_source(self):
        order = self.book([self.flight()])
        draft = self.draft()
        self.assertNotIn("air", draft["data"]["master"])
        self.act(order, "accept", dict(evidence="Confirmed by carrier"))
        self.use(self.issuing_lead, self.workspace)
        self.act_on(draft, "publish", 409)
        self.act_on(draft, "discard")
        self.use(self.owner, self.workspace)
        draft = self.draft()
        self.assertIn("air", draft["data"]["master"])
        AirBooking.objects.filter(workspace=self.workspace).update(review=True)
        self.use(self.issuing_lead, self.workspace)
        self.act_on(draft, "publish", 409)

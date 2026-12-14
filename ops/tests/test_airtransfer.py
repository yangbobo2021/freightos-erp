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
        self.order(
            [
                self.flight("PN101", end="NRT", at=5, eta=9),
                self.flight("PN102", start="NRT", at=12, eta=25),
            ],
            "Partial first",
            dict(self.half, pieces=5, weight="50", volume="0.5"),
        )
        partial = self.draft()
        self.assertNotIn("air", partial["data"]["master"])
        self.act_on(partial, "discard")
        self.order(
            [self.flight("PN103", at=28, eta=48)],
            "Second",
            dict(self.half, pieces=7, weight="70", volume="0.7"),
        )
        x = self.publish(self.draft())
        air = x["data"]["master"]["air"]
        self.assertEqual(
            [[f["code"] for f in item["flights"]] for item in air["batches"]],
            [["PN101", "PN102"], ["PN103"]],
        )
        amounts = [(5, 50, Decimal("0.5")), (7, 70, Decimal("0.7"))]
        for batch, expected in zip(air["batches"], amounts, strict=True):
            (row,) = batch["loads"]
            self.assertEqual(
                (row["pieces"], Decimal(row["weight"]), Decimal(row["volume"])), expected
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
        p = self.read(x, method="air")
        self.assertEqual(p["transport"]["existing"], 1)
        self.receive(x, p, status=400, method="air")
        result = self.receive(x, p, method="air", checked=True)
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
        self.assertEqual(Shipment.objects.get(workspace=self.remote).stage, "draft")
        house = local.houses.get()
        for order, expected in zip(local.bookings.order_by("pk"), amounts, strict=True):
            load = order.loads.get()
            self.assertEqual(load.house_id, house.pk)
            self.assertEqual((load.pieces, load.weight, load.volume), expected)
            self.assertEqual((order.pieces, order.weight, order.volume), expected)
        self.assertEqual((house.pieces, house.weight, house.volume), (12, 120, Decimal("1.2")))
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

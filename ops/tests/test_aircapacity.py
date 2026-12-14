# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Check each constraint at the write boundary, independent of a route recommendation."""

from decimal import Decimal

from ops.air.models import AirBooking, AirLoad, Hop

from .air import AirCase


class CapacityTests(AirCase):
    def space(self, flight):
        r = self.extra(flight)["remaining"]
        return r["pieces"], Decimal(str(r["weight"])), Decimal(str(r["volume"]))

    def test_every_sector_checks_all_dimensions_even_if_space_is_requested_manually(self):
        file = self.setup_file(2)
        first = self.flight("PN201", "PVG", "DOH", 4, 12)
        full = 24, Decimal("240"), Decimal("2.400")
        for code, limit in (
            ("PN202", {"pieces": 23}),
            ("PN203", {"weight": "239.999"}),
            ("PN204", {"volume": "2.399"}),
        ):
            with self.subTest(flight=code):
                end = self.flight(code, "DOH", "FRA", 14, 21, **limit)
                original = self.space(end)
                response = self.act(file, "request", self.book_data([first, end], code), 400)
                self.assertIn(code + " 剩余件数、重量或体积不足", str(response))
                self.assertFalse(AirBooking.objects.exists())
                self.assertFalse(AirLoad.objects.exists())
                self.assertFalse(Hop.objects.exists())
                self.assertEqual(self.space(first), full)
                self.assertEqual(self.space(end), original)
        last = self.flight("PN205", "DOH", "FRA", 14, 21)
        held = self.book([first, last])
        self.assertEqual(AirLoad.objects.count(), 2)
        self.assertEqual(Hop.objects.filter(active=True).count(), 2)
        for flight in (first, last):
            self.assertEqual(self.space(flight), (0, 0, 0))
        self.act(held, "decline", {"evidence": "Carrier returned the allotment"})
        for flight in (first, last):
            self.assertEqual(self.space(flight), full)
        self.assertEqual(AirBooking.objects.get().state, "rejected")
        self.assertFalse(Hop.objects.filter(active=True).exists())
        self.assertEqual(Hop.objects.filter(retired="Carrier returned the allotment").count(), 2)

        # Only the first leg is shared with the earlier master.
        self.setup_file()
        separate = self.flight("PN206", "DOH", "FRA", 16, 23)
        earlier = self.book([first, separate], "Other")
        self.act(earlier, "accept", dict(evidence="Confirmed partial load"))
        partial = (12, 120, Decimal("1.2"))
        self.assertEqual(self.space(first), partial)
        self.assertEqual(self.space(last), full)
        contender = self.setup_file(2)
        request = self.book_data([first, last], "Conflicting first leg")
        rejected = self.act(contender, "request", request, 400)
        self.assertIn("PN201 剩余件数、重量或体积不足", str(rejected))
        self.assertEqual(self.space(first), partial)
        self.assertEqual(self.space(last), full)
        self.assertEqual(self.space(separate), partial)
        self.assertFalse(AirBooking.objects.filter(file_id=contender["id"]).exists())
        self.assertEqual(AirBooking.objects.get(pk=earlier["id"]).state, "confirmed")
        self.assertCountEqual(
            list(Hop.objects.filter(active=True).values_list("booking_id", "flight_id")),
            [(earlier["id"], first["id"]), (earlier["id"], separate["id"])],
        )
        self.assertEqual(AirLoad.objects.filter(booking_id=earlier["id"]).count(), 1)

    def test_existing_hold_blocks_a_different_master_until_released(self):
        self.setup_file()
        flight = self.flight("PN221", pieces=12, weight="120", volume="1.2")
        first = self.book([flight], "Other file")
        self.assertEqual(self.space(flight), (0, 0, 0))
        second_file = self.setup_file()
        d = self.book_data([flight], "Second file")
        self.assertIn("PN221 剩余件数", str(self.act(second_file, "request", d, 400)))
        self.assertEqual(AirBooking.objects.count(), 1)
        self.assertEqual(self.space(flight), (0, 0, 0))
        self.act(first, "decline", dict(evidence="No longer flying"))
        self.assertEqual(self.space(flight), (12, 120, Decimal("1.2")))
        second = self.act(second_file, "request", d)
        self.act(second, "accept", dict(evidence="Second accepted"))
        self.assertEqual(self.space(flight), (0, 0, 0))
        confirmed = AirBooking.objects.get(state="confirmed")
        self.assertEqual((confirmed.pk, confirmed.file_id), (second["id"], second_file["id"]))
        self.assertEqual(AirBooking.objects.get(pk=first["id"]).state, "rejected")
        self.assertEqual(
            list(
                Hop.objects.order_by("booking_id").values_list("booking_id", "flight_id", "active")
            ),
            [(first["id"], flight["id"], False), (second["id"], flight["id"], True)],
        )

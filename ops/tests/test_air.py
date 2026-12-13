# SPDX-FileCopyrightText: 2026 yangbobo2021
from uuid import uuid4

from ops.air.models import AirBooking, AirFile, Hop, Waybill
from ops.models import Audit, Role, Task

from .air import AirCase


class AirTests(AirCase):
    def test_local_flight_clocks_resolve_exact_airports_for_registration_and_changes(self):
        hits = self.call("get", "airports", {"exact": "JFK"})
        self.assertEqual([row["time_zone"] for row in hits], ["America/New_York"])
        self.assertEqual(self.call("get", "airports", dict(exact="usjfk")), hits)
        pair = self.call("get", "airports", {"exact": ["CNPVG", "NRT"]})
        self.assertEqual([a["time_zone"] for a in pair], ["Asia/Shanghai", "Asia/Tokyo"])
        for wrong in ("", "CNJFK", "New York", "JFK1"):
            self.assertEqual(self.call("get", "airports", dict(exact=wrong)), [])
        form = self.call("get", "work/flights/0/new")

        def stations(form):
            return {f["name"]: f.get("station") for f in form["fields"] if f["kind"] == "instant"}

        self.assertEqual(
            stations(form), dict(cutoff="origin", depart="origin", arrive="destination")
        )
        self.add("flights", self.flight_data(depart="2027-11-07T01:35"), 400)
        flight = self.flight(
            start="PVG",
            end="JFK",
            cutoff="2027-11-06T12:00+08:00",
            depart="2027-11-06T16:00+08:00",
            arrive="2027-11-07T01:35-04:00",
        )
        self.assertEqual(
            stations(self.form(flight, "impact")),
            dict(cutoff="CNPVG", depart="CNPVG", arrive="USJFK"),
        )
        self.assertIn("01:35 -0400", str(self.view(flight)))
        options = self.act(
            flight,
            "impact",
            dict(
                operation="reschedule",
                arrive="2027-11-07T01:35-05:00",
                evidence="Updated itinerary",
            ),
        )
        self.assertIn("01:35 -0500", str(options))

    def test_waybill_ranges_issue_void_and_access(self):
        data = {
            "carrier": "Pine Air",
            "prefix": "912",
            "start": 1234567,
            "quantity": 3,
            "supply": "S-100",
        }
        self.add("waybills", {**data, "start": 9999999}, 400)
        self.add("waybills", {**data, "prefix": "12"}, 400)
        self.add("waybills", {**data, "a": True}, 400)
        key = str(uuid4())
        stock = self.add("waybills", data, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(self.add("waybills", data, HTTP_IDEMPOTENCY_KEY=key), stock)
        self.assertEqual(stock["number"], "912-12345675")
        self.add("waybills", {**data, "start": 1234569}, 400)
        self.assertEqual(Waybill.objects.count(), 3)
        c = self.master("")
        bind = {"consol": c["id"], "evidence": "Signed out"}
        self.use(self.member(Role.VIEWER), self.workspace)
        self.assertTrue(self.call("get", "work"))
        self.assertEqual(self.view(stock)["commands"], [])
        self.act(stock, "issue", bind, 403)
        self.use(self.owner, self.remote)
        self.assertEqual(self.call("get", "work/waybills")["count"], 0)
        self.call("get", stock["link"][1:], status=404)
        other = self.add("waybills", data)
        self.act(other, "issue", bind, 400)
        self.use(self.owner, self.workspace)
        self.act(stock, "issue", bind)
        self.act(stock, "void", {"evidence": "bad print"}, 409, 1)
        self.assertEqual(self.call("get", f"consols/{c['id']}")["mbl"], stock["number"])
        self.call("patch", f"consols/{c['id']}", {"mbl": "922-12345675"}, 400, 2)
        self.act(stock, "void", {"evidence": "bad print"})
        self.assertFalse(self.call("get", f"consols/{c['id']}")["mbl"])
        self.act(stock, "issue", bind, 400)
        self.assertEqual(
            self.call("get", "work/waybills", {"state": "void", "q": "912-12"})["count"], 1
        )
        self.assertTrue(
            Audit.objects.filter(workspace=self.workspace, action="register_range").exists()
        )

    def test_master_reconciliation_and_protected_originals(self):
        c = self.master()
        a, b = self.job(c), self.job(c, "B")
        self.add("air-files", self.open_data(c), 400)
        self.assertFalse(Waybill.objects.exists())
        f = self.add("air-files", self.open_data(c, 2))
        self.assertEqual(len(self.extra(f)["houses"]), 2)
        self.assertEqual(len(self.view(f)["content"]["prints"]), 6)
        self.add("air-files", self.open_data(c, 2), 400)
        self.assertEqual(self.call("get", "work/air-files", {"shipment": b["id"]})["count"], 1)
        self.call("patch", f"shipments/{a['id']}", {"volume": "2"}, 400, 2)
        self.call("patch", f"consols/{c['id']}", {"carrier": "Other"}, 400, 2)
        wb = Waybill.objects.get()
        self.call("post", f"work/waybills/{wb.pk}/void", {"evidence": "no"}, 400, 1)
        self.advance("booked", a, 400)
        self.act(f, "cancel", {"evidence": "shipping instructions changed"})
        self.call("patch", f"shipments/{a['id']}", {"volume": "1.3"}, 200, 2)
        direct = self.setup_file(direct=True)
        self.assertEqual(self.extra(direct)["mawb"], self.extra(direct)["houses"][0]["label"])
        self.assertEqual(len(self.view(direct)["content"]["prints"]), 3)

    def test_timed_routes_capacity_recheck_and_booking_lifecycle(self):
        f = self.setup_file(2)
        self.add("flights", self.flight_data(depart="2026-01-01T20:00:00"), 400)
        self.add("flights", self.flight_data(start="ZZZ"), 400)
        p = self.flight("PN201", "PVG", "DOH", 4, 12)
        q = self.flight("PN202", "DOH", "FRA", 14, 21)
        self.flight("PN203", "DOH", "FRA", 13, 18)
        self.flight("PN204", "PVG", "FRA", 16, 18, weight="239.999")
        self.flight("PN205", "PVG", "FRA", 16, 18, pieces=23)
        self.flight("PN206", "PVG", "FRA", 16, 18, volume="2.399")
        self.flight("PN207", "PVG", "FRA", 2, 20, cutoff=self.t(-1))
        direct = self.flight()
        choices = self.act(f, "plan", self.routing())["preview"]["options"]
        self.assertEqual(len(choices), 2)
        self.assertEqual(choices[0]["title"][0], "PN201 → PN202")
        self.assertEqual(
            self.act(f, "plan", self.routing(priority="transfer"))["preview"]["options"][0][
                "title"
            ][0],
            "PN001",
        )
        self.assertEqual(AirBooking.objects.count(), 0)
        self.assertNotIn("+0000", str(self.view(p)["content"]["sections"][0]))
        self.act(
            q, "capacity", {"weight": 300, "pieces": 24, "volume": 3, "evidence": "Space restored"}
        )
        args = {**choices[0]["values"], "request_ref": "X"}
        self.act(f, "request", args, 409)
        self.act(f, "request", self.book_data([q, p]), 400)
        order = self.book([p, q])
        self.assertEqual(self.extra(p)["remaining"]["pieces"], 0)
        self.assertEqual(self.extra(q)["remaining"]["pieces"], 0)
        self.act(p, "capacity", {"pieces": 1, "weight": 50, "volume": 2, "evidence": "test"}, 400)
        self.act(f, "request", self.book_data([direct], "Y"), 400)
        self.act(order, "decline", {"evidence": "R-12"})
        self.assertEqual(self.extra(p)["remaining"]["pieces"], 24)
        self.assertEqual(self.extra(order)["state"], "rejected")
        order = self.book([direct], "Y")
        self.advance("booked", code=400)
        self.act(order, "accept", {"evidence": "CK"})
        self.advance("booked")
        self.advance("loaded", code=400)
        self.act(order, "cancel", {"evidence": "Customer change"})
        self.assertEqual(self.extra(direct)["remaining"]["pieces"], 24)
        self.assertFalse(Hop.objects.filter(active=True).exists())

    def test_delay_impact_tasks_misconnection_and_replan(self):
        file = self.setup_file(2)
        p = self.flight("PN301", "PVG", "DOH", 3, 12)
        q = self.flight("PN302", "DOH", "FRA", 15, 22)
        alt = self.flight("PN303", "DOH", "FRA", 20, 30)
        order = self.book([p, q])
        self.act(order, "accept", {"evidence": "OK 34"})
        data = {"operation": "reschedule", "arrive": self.t(14), "evidence": "Delay of PN301"}
        preview = self.act(p, "impact", data)["preview"]["options"][0]
        self.assertIn("需改配", str(preview))
        self.assertFalse(Task.objects.exists())
        self.act(p, "apply", {**preview["values"], "arrive": self.t(13)}, 409)
        self.act(p, "apply", preview["values"])
        self.assertTrue(self.extra(order)["review"])
        self.assertEqual(Task.objects.filter(completed_at=None).count(), 2)
        self.act(order, "check", {"evidence": "Cannot keep"}, 400)
        self.advance("booked", code=400)
        search = {"earliest": self.t(1), "latest": self.t(32)}
        options = self.act(order, "replan", search)["preview"]["options"]
        self.assertEqual(len(options), 1)
        self.act(order, "replace", {**options[0]["values"], "evidence": "New connection"})
        self.assertFalse(self.extra(order)["review"])
        self.assertEqual(self.extra(order)["segments"][1]["flight"], alt["id"])
        self.assertEqual(self.extra(q)["remaining"]["pieces"], 24)
        self.assertEqual(self.extra(alt)["remaining"]["pieces"], 0)
        self.assertFalse(Task.objects.filter(completed_at=None).exists())
        self.advance("booked")
        self.assertEqual(Hop.objects.filter(active=False).count(), 2)
        self.assertTrue(AirFile.objects.filter(pk=file["id"]).exists())

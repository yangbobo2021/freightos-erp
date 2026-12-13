# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import Role, Task
from ops.rail.models import WagonEvent

from .rail import RailCase, station_data


class RailCardsTests(RailCase):
    def test_stations_cover_network_scope_rail_services_and_independent_approval(self):
        data = station_data(self.carrier, "BER", "DEBER")
        self.add("rail-stations", dict(data, gauges=data["gauges"] * 2), 400)
        self.add("rail-stations", dict(data, services=[{"service": "siding"}]), 400)
        self.add("rail-stations", dict(data, zone="Nowhere"), 400)
        one = self.add("rail-stations", data)
        self.act(one, "review", self.accept, 400)
        self.review(one)
        self.add("rail-stations", dict(data, code="ber"), 409)
        self.station("BER", network="OTHER")
        self.station("BER-2")
        self.assertEqual(self.call("get", "work/rail-stations", dict(place="DEBER"))["count"], 3)
        self.party(self.member(Role.SALES))
        self.call("get", "work/rail-stations", status=403)
        self.party(ws=self.remote)
        self.call("get", one["link"][1:], status=404)
        self.add("rail-stations", data, 400)

    def test_vehicle_identity_check_digit_registry_and_layouts(self):
        # Published check digit example in Appendix 6 of EU 2018/1614.
        w = self.card("33 84 4796 100 – 8", scheme="evn")
        self.assertEqual(self.extra(w)["serial"], "338447961008")
        self.card("33 84 4796 100-9", 400, scheme="evn")
        self.card("33 84 4796 1008", 409, authority="OTHER", scheme="evn")
        self.card("TSTX 000564", scheme="mark")
        self.card("TSTX564", 409, scheme="mark")
        self.card("ABCDE171", 400, scheme="mark")
        self.card("CT-11")
        self.card("CT-11", authority="OTHER")
        self.card("CT-12", 400, kind="well")
        self.card("CT-12", 400, kind="flat", patterns=[dict(pattern="20GP+20HQ")])
        self.card(
            "CT-12",
            400,
            kind="flat",
            patterns=[dict(pattern=x) for x in ["40HQ+20GP", "20GP+40HQ"]],
        )
        self.card("CT-12", kind="flat", patterns=[dict(pattern="20GP+20GP")])
        self.card("TP", 400, kind="tank", shared=True)
        self.card("CT", 400, inspection=self.date(-200))

    def test_holds_position_release_renewal_and_receipt_guards(self):
        self.line()
        s = self.station("P", "ATVIE", services=["full"])
        r = self.card("E6")
        self.act(r, "review", self.accept, 400)
        self.review(r)
        self.act(r, "receive", self.trace(-4, station=s["id"]), 400)
        self.act(r, "receive", self.trace(-4, station=self.a["id"]))
        self.act(self.a, "withdraw", self.proof, 400)
        self.act(r, "handover", self.trace(-6), 400)
        self.act(r, "handover", self.trace(-3))
        self.act(r, "handover", self.trace(-3), 409)
        self.act(r, "hold", self.trace(-2))
        self.assertTrue(self.extra(r)["held"])
        self.act(r, "resume", self.trace(-1), 400)
        self.party(self.lead)
        self.act(r, "resume", self.trace(-1))
        self.party()
        self.assertFalse(self.extra(r)["held"])
        self.act(r, "release", self.trace())
        self.assertIsNone(self.extra(r)["station"])
        self.assertEqual(WagonEvent.objects.count(), 5)
        new = dict(reference="B", end=self.date(120), inspection=self.date(119), **self.proof)
        req = self.act(r, "renew", new)
        self.act(r, "renew", new, 409)
        self.act(r, "withdraw", self.proof, 400)
        self.review(req)
        self.assertEqual(self.extra(r)["end"], self.date(120))
        self.assertEqual(
            Task.objects.get(work_link=r["link"], completed_at=None).due_on.isoformat(),
            self.date(112),
        )
        self.act(r, "renew", new, 400)
        self.act(r, "withdraw", self.proof)
        self.assertFalse(Task.objects.filter(work_link=r["link"], completed_at=None).exists())
        self.act(self.a, "withdraw", self.proof)

    def test_gauge_and_rights_must_match_actual_custody_date(self):
        self.line()
        r = self.card("T1", gauge=1520, start=self.date(-1))
        self.review(r)
        self.act(r, "receive", self.trace(-72, station=self.b["id"]), 400)
        self.act(r, "receive", self.trace(0, station=self.a["id"]), 400)
        self.act(r, "receive", self.trace(0, station=self.b["id"]))
        self.assertEqual(self.extra(r)["station"], self.b["id"])

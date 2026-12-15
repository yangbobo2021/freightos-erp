# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from zoneinfo import ZoneInfo

from ops.air.guards import waybill_code
from ops.models import Shipment

from .air import AirCase


class AirTargetCase(AirCase):
    def day(self, hours):
        zone = ZoneInfo(self.workspace.time_zone)
        return str((self.base + timedelta(hours=hours)).astimezone(zone).date())

    def quoted(self, deadline=48, sell="3.4"):
        mail = self.create("inbox", dict(subject="ETA", body="Arrive by " + self.day(deadline)))
        self.call(
            "post",
            f"inbox/{mail['id']}/review",
            dict(customer=self.customer["id"], fields=mail["fields"]),
            200,
            1,
        )
        self.source = mail
        q = self.create(
            "quotes",
            dict(
                **self.route,
                equipment="LOOSE",
                category="general",
                basis="chargeable",
                increment="0.5",
                currency="USD",
                carrier="Pine Air",
                buy="2.2",
                sell=sell,
                valid_until=self.day(192),
                estimated_on=self.day(24),
                quantity=1,
                goods="Books",
                customer=self.customer["id"],
                volume="1.2",
                weight="120",
                enquiry=mail["id"],
                enquiry_version=2,
            ),
        )
        self.call("post", f"quotes/{q['id']}/review", dict(decision="approved"), 200, 1)
        return self.call(
            "post", f"quotes/{q['id']}/accept", dict(evidence="Purchase order"), 201, 2
        )

    def update(self, job, **data):
        return self.call(
            "patch",
            f"shipments/{job['id']}",
            data,
            200,
            self.call("get", f"shipments/{job['id']}")["version"],
        )

    def load_job(self, index=0):
        return self.call("get", f"shipments/{self.jobs[index]['id']}")

    def report(self, by="created", on=None, report="service"):
        args = dict(report=report, by=by)
        if on:
            args.update(from_on=on, through=on)
        return self.call("get", "performance", args)["current"]


class AirService(AirTargetCase):
    def test_split_connection_compares_last_batch_to_customer_date_and_replans(self):
        master = self.master()
        job = self.update(self.quoted(), consol=master["id"], hbl="PF-SPLIT", packages=12)
        self.jobs = [job]
        self.file = self.add("air-files", self.open_data(master))
        house = self.extra(self.file)["houses"][0]["id"]
        self.allocations = [dict(house=house, pieces=6, weight="60", volume="0.6")]
        p = self.flight("PN601", "PVG", "DOH", 5, 14)
        q = self.flight("PN602", "DOH", "FRA", 18, 30)
        first = self.book([p, q])
        self.act(first, "accept", dict(evidence="Accepted"))
        state = self.load_job()
        self.assertEqual(state["air_plan"]["unassigned"], 6)
        self.assertEqual(state["commitment"]["result"], "pending")
        self.assertIsNone(state["commitment"]["planned"])
        self.assertEqual(self.report()["measures"]["pending_plan"]["value"], "1")
        self.assertEqual(self.report("eta", master["eta"])["count"], 0)
        flight = self.flight("PN603", at=62, eta=78)
        last = self.book([flight], "Last")
        self.assertIsNone(self.load_job()["air_plan"]["etd"])
        self.act(last, "accept", dict(evidence="Second allocation"))
        state = self.load_job()
        self.assertEqual(state["commitment"]["result"], "risk")
        self.assertEqual(state["commitment"]["planned"], self.day(78))
        self.assertEqual(state["air_plan"]["etd"], self.day(62))
        self.assertEqual(state["air_plan"]["batches"][0]["flights"][1]["code"], "PN602")
        for k, t in (("etd", 62), ("eta", 78)):
            for r in ("service", "volume"):
                self.assertEqual(self.report(k, self.day(t), r)["count"], 1)
        self.assertEqual(self.report()["measures"]["changed"]["value"], "1")

        def risks():
            return [
                a
                for a in self.call("get", "decisions", dict(group="air"))["results"]
                if a["kind"] == "air_target"
            ]

        (risk,) = risks()
        self.assertEqual(risk["due"], self.day(48))
        values = self.act(flight, "impact", dict(operation="cancel", evidence="Notice"))["preview"][
            "options"
        ][0]["values"]
        self.act(flight, "apply", values)
        state = self.load_job()
        self.assertEqual(state["air_plan"]["phase"], "review")
        self.assertIsNone(state["commitment"]["planned"])
        self.assertFalse(risks())
        self.assertEqual(self.report("eta", self.day(78))["count"], 0)
        replacement = self.flight("PN604", at=26, eta=36)
        self.act(
            last,
            "replace",
            dict(flights=[dict(flight=replacement["id"])], evidence="Connection changed"),
        )
        trace = self.call("get", f"inbox/{self.source['id']}")["progress"]["shipment"]
        self.assertEqual(trace["result"], "on_track")
        self.assertEqual(trace["planned"], self.day(36))
        self.assertEqual(self.report("eta", self.day(36))["count"], 1)
        self.assertFalse(risks())
        self.assertEqual(self.load_job()["sailing"]["eta"], master["eta"])

    def test_different_houses_on_one_master_and_timezone_boundary(self):
        self.workspace.time_zone = "America/New_York"
        self.workspace.save(update_fields=["time_zone"])
        self.setup_file(2)
        when = (self.base + timedelta(days=2)).replace(hour=2, minute=30)
        delta = (when - self.base).total_seconds() / 3600
        p = self.flight("PN123", at=delta - 12, eta=delta)
        q = self.flight("PN125", at=delta + 12, eta=delta + 24)
        a = self.book([p], allocations=self.allocations[:1])
        b = self.book([q], "Other", allocations=self.allocations[1:])
        for order in (a, b):
            self.act(order, "accept", dict(evidence="Ack"))
        self.assertNotEqual(str(when.date()), self.day(delta))
        self.assertEqual(self.load_job()["air_plan"]["eta"], self.day(delta))
        self.assertEqual(self.load_job(1)["air_plan"]["eta"], self.day(delta + 24))
        self.assertEqual(self.report("eta", self.day(delta))["count"], 1)
        self.assertEqual(self.report("eta", self.day(delta + 24))["count"], 1)
        update = self.act(
            q, "impact", dict(operation="reschedule", arrive=self.t(delta + 48), evidence="Late")
        )["preview"]["options"][0]["values"]
        self.act(q, "apply", update)
        self.assertEqual(self.report("eta", self.day(delta + 48))["count"], 0)
        self.act(b, "check", dict(evidence="Confirmed change"))
        self.assertEqual(self.report("eta", self.day(delta + 48))["count"], 1)
        self.assertEqual(self.load_job()["air_plan"]["eta"], self.day(delta))
        self.assertEqual(self.load_job(1)["air_plan"]["eta"], self.day(delta + 48))

    def test_confirmed_plan_retains_original_and_counts_delay_from_flight_in_ai(self):
        self.route["direction"] = "import"
        c = self.create(
            "consols",
            dict(
                **self.route,
                carrier="Pine Air",
                mbl=waybill_code("911", 9989),
                vessel="A330",
                voyage="PN606",
                etd=self.day(-120),
                eta=self.day(-72),
            ),
        )
        self.jobs = [self.job(c)]
        self.file = self.add("air-files", self.open_data(c))
        self.allocations = [
            dict(h["remaining"], house=h["id"]) for h in self.extra(self.file)["houses"]
        ]
        p = self.flight("PN606", at=-70, eta=-30)
        b = self.book([p], recorded=True, confirmation="Historical")
        self.act(self.file, "review", dict(house=self.allocations[0]["house"], evidence="Signed"))
        self.advance("booked", at=-80)
        self.act(b, "pack", dict(receipt="Station"))
        for kind, hr in (("receive", -73), ("depart", -70), ("arrive", -30)):
            self.act(b, kind, dict(at=self.t(hr), evidence="Log"))
        self.act(b, "handover", dict(evidence="All"))
        self.advance("departed", at=-70)
        (tip,) = [x for x in self.load_job()["followups"] if x["code"] == "arrival"]
        self.assertIn(self.day(-30), tip["notes"])
        self.advance("arrived", at=-30)
        totals = self.report("eta", self.day(-30))["measures"]
        self.assertEqual(totals["eta_hit"]["value"], "0.00")
        self.assertEqual(totals["current_eta_hit"]["value"], "100.00")
        from ops.application.reliability import reliability

        source = reliability(self.workspace, self.route, ["Pine Air"])["Pine Air"]
        self.assertEqual((source["n"], source["late"]), (1, 0))
        self.assertEqual(source["examples"][0]["id"], Shipment.objects.get().pk)

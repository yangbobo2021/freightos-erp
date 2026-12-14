# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ops.models import Enquiry, Membership, Task

from .air import AirCase
from .sea import SeaCase
from .test_questions import Ask


class SeaActivity(SeaCase):
    def report(self, report="ocean", **kw):
        return self.call("get", "performance", dict(report=report, **kw))

    def test_report_initial_acceptance_automation_and_future_reference_is_not_self(self):
        r = self.booking()
        self.attach(r, self.job())
        self.request(r, via="portal")
        self.response(r, "change", via="exchange")
        self.request(r, at=self.when(-23), via="exchange")
        self.response(r, at=self.when(-22), reference="BKG-10", via="manual")
        first = self.report("forward")
        self.assertIsNone(first["current"]["measures"]["history"]["value"])
        next_booking = self.booking(consol=self.sailing()["id"])
        self.attach(next_booking, self.job())
        self.request(next_booking)
        self.response(next_booking, via="manual")
        data = self.report(group="channel")
        values = data["current"]["measures"]
        self.assertEqual(values["booking"]["value"], "2")
        self.assertEqual(values["acceptance"]["value"], "50.00")
        self.assertEqual(values["converted"]["value"], "100.00")
        self.assertEqual(values["response"]["value"], "1.67")
        self.assertEqual(values["first_response"]["value"], "2.00")
        self.assertEqual(values["first_response"]["n"], 2)
        self.assertEqual(values["automation"]["value"], "50.00")
        self.assertEqual(values["auto_reply"]["value"], "33.33")
        self.assertEqual(values["manual_share"]["value"], "50.00")
        self.assertEqual(values["manual_reply"]["value"], "66.67")
        self.assertEqual(values["manual_reply"]["denominator"], "3")
        self.assertEqual(values["unknown"]["value"], "1")
        self.assertEqual(data["group_count"], 3)
        self.assertEqual(self.report("ocean", f_reply="change")["current"]["count"], 1)
        pending = self.booking(consol=self.sailing()["id"])
        self.attach(pending, self.job())
        self.request(pending)
        future = self.report("forward")
        totals = future["current"]["measures"]
        self.assertEqual((totals["confirmed"]["value"], totals["open"]["value"]), ("2", "1"))
        self.assertEqual(totals["history"]["value"], "50.00")
        self.assertEqual(totals["with_history"]["value"], "3")
        self.assertEqual(self.report()["current"]["measures"]["manual_reply"]["denominator"], "3")
        self.assertEqual(self.report("ocean", by="answered")["current"]["count"], 3)
        self.response(pending, "reject", reference="")
        self.assertEqual(self.report("forward")["current"]["count"], 2)
        self.assertEqual(self.report("ocean")["current"]["measures"]["rejected"]["value"], "1")

    def test_written_reconciliation_does_not_count_as_instant_reply(self):
        b = self.confirmed(self.job())
        payload = dict(consol=self.service["id"], notice=f"ETD {self.date(4)} ETA {self.date(17)}")
        rev = self.call("get", f"consols/{self.service['id']}")["version"]
        preview = self.call("post", "schedule/preview", payload, version=rev)
        self.create("schedule", dict(payload, signature=preview["signature"]), version=rev)
        self.act(b, "reconcile", dict(evidence="Confirmed revised sailing"))
        totals = self.report()["current"]["measures"]
        self.assertEqual(totals["requests"]["value"], "2")
        self.assertEqual(totals["supplement"]["value"], "1")
        self.assertEqual(totals["response"]["value"], "2.00")
        self.assertEqual(totals["response"]["n"], 1)
        self.assertIsNone(totals["automation"]["value"])
        self.assertIsNone(totals["manual_share"]["value"])
        self.assertIsNone(totals["manual_reply"]["value"])
        self.assertEqual(totals["unknown"]["value"], "1")

    def test_operational_work_omits_disabled_extensions_and_tracks_resolution(self):
        job = self.job()
        payload = dict(due_on=self.date(-2), title="Review", priority="high")
        self.create("tasks", dict(payload, shipment=job["id"]))
        task = self.create("tasks", dict(payload, title="Resolve"))
        self.call(
            "post",
            f"tasks/{task['id']}/complete",
            dict(resolution="Resolved"),
            version=task["version"],
        )
        Task.objects.create(
            workspace=self.workspace, number="EXT", work_link="/work/rail-runs/1", **payload
        )
        user = self.member("service")
        self.use(user, self.workspace)
        report = self.report("tasks", group="kind")
        values = report["current"]["measures"]
        self.assertEqual(report["current"]["count"], 2)
        self.assertEqual(values["overdue"]["value"], "1")
        self.assertEqual(values["urgent"]["value"], "1")
        self.assertEqual(values["unassigned"]["value"], "1")
        self.assertEqual(values["ontime"]["n"], 1)
        self.assertEqual(values["ontime"]["value"], "0.00")
        closed = self.report("tasks", by="completed")
        self.assertEqual(closed["current"]["count"], 1)
        self.assertEqual(closed["results"][0]["number"], task["number"])

    def test_quote_denominator_includes_alternatives_but_access_is_commercial(self):
        e = Enquiry.objects.create(
            workspace=self.workspace,
            number="IQ07",
            subject="Booking",
            state="reviewed",
            reviewed_by=Membership.objects.get(workspace=self.workspace, user=self.owner),
            reviewed_at=timezone.now(),
            customer_id=self.owner_org["id"],
        )
        price = dict(
            customer=self.owner_org["id"],
            quantity=1,
            equipment="20GP",
            currency="USD",
            buy="470",
            sell="570",
            valid_until=self.date(5),
            carrier="North",
            **self.lane,
        )
        a = self.create("quotes", dict(price, enquiry=e.pk))
        self.create("quotes", dict(price, carrier="West", enquiry=e.pk))
        self.call("post", f"quotes/{a['id']}/review", dict(decision="approved"), version=1)
        self.create(f"quotes/{a['id']}/accept", dict(evidence="Email"), HTTP_IF_MATCH="2")
        self.assertEqual(self.report("quotes", by="accepted")["current"]["count"], 1)
        r = self.report("quotes")
        vals = r["current"]["measures"]
        self.assertEqual(
            (vals["enquiries"]["value"], vals["accepted"]["value"], vals["void"]["value"]),
            ("1", "1", "1"),
        )
        self.assertEqual(vals["conversion"]["value"], "50.00")
        for role in ("ops", "viewer"):
            self.use(self.member(role), self.workspace)
            self.call("get", "performance", dict(report="quotes"), 400)
            self.assertNotIn(
                "quotes",
                [x["key"] for x in self.call("get", "performance", dict(meta=1))["reports"]],
            )


class AirActivity(Ask, AirCase):
    def report(self, report="flights", **kw):
        return self.call("get", "performance", dict(report=report, **kw))

    def review(self):
        self.act(self.file, "review", dict(house=self.allocations[0]["house"], evidence="Reviewed"))

    def finish(self, o, depart, arrive, receipt="PAL-1"):
        self.act(o, "pack", dict(receipt=receipt))
        for event, at in (
            ("receive", depart - 1),
            ("depart", depart),
            ("arrive", arrive),
            ("handover", None),
        ):
            self.act(
                o, event, dict(evidence="Checked", **({"at": self.t(at)} if at is not None else {}))
            )

    def test_prior_confirmation_has_no_response_interval_and_replaced_segment_excluded(self):
        self.setup_file(direct=True)
        self.review()
        first = self.flight("PN10", "PVG", "DOH", -32, -24)
        original = self.flight("PN11", "DOH", "FRA", -20, -13)
        other = self.flight("PN12", "DOH", "FRA", -12, -5)
        order = self.book([first, original], recorded=True, confirmation="Confirmed earlier")
        self.finish(order, -32, -21)
        self.act(
            order,
            "replace",
            dict(evidence="Revised", flights=[dict(flight=other["id"])], recorded=True),
        )
        self.finish(order, -12, -5, "PAL-2")
        report = self.report(group="flight")
        self.assertEqual({g["key"] for g in report["groups"]}, {"PN10", "PN12"})
        v = report["current"]["measures"]
        self.assertEqual(v["jobs"]["value"], "1")
        self.assertEqual(v["flights"]["value"], "2")
        self.assertEqual(v["files"]["value"], "1")
        self.assertEqual(v["kg"]["value"], "240.000")
        self.assertEqual(v["first_kg"]["value"], "120.000")
        self.assertEqual(v["arr_ontime"]["value"], "50.00")
        self.assertEqual(v["arr_delay"]["value"], "90.00")
        self.assertEqual(self.report(f_leg="transfer")["current"]["count"], 1)
        booking = self.report("air")["current"]["measures"]
        self.assertEqual(booking["received"]["value"], "1")
        self.assertIsNone(booking["response"]["value"])
        self.assertEqual(booking["original_ontime"]["value"], "0.00")
        self.assertEqual(
            booking["original_delay"], dict(n=1, value="480.00", sum="480", denominator="1")
        )
        self.assertEqual(booking["rebooked"]["value"], "1")
        result = self.ask("近30天空运订舱原订平均到达延误按航司")["proof"]
        self.assertEqual(result["report"]["value"], "480.00")
        self.assertIn("PN11", result["records"][0]["note"])
        self.assertIn("末程实际到达", result["records"][0]["note"])
        self.assertEqual(self.ask("近30天首程毛重按航司")["proof"]["report"]["value"], "120.000")
        self.assertEqual([x["code"] for x in self.extra(order)["first_plan"]], ["PN10", "PN11"])
        from ops.air.models import AirBooking

        # Pre-upgrade records have no defensible baseline.
        AirBooking.objects.filter(pk=order["id"]).update(first_plan=[])
        legacy = self.report("air")["current"]["measures"]
        self.assertIsNone(legacy["original_ontime"]["value"])
        self.assertIsNone(legacy["original_delay"]["value"])

    def test_split_house_shared_flight_counted_once(self):
        self.setup_file()
        self.review()
        flight = self.flight(at=-24, eta=-10)
        allocations = [dict(house=self.allocations[0]["house"], weight="60", pieces=6, volume=".6")]
        for i in (1, 2):
            order = self.book(
                [flight],
                f"SPLIT-{i}",
                recorded=True,
                confirmation="Checked",
                allocations=allocations,
            )
            self.finish(order, -24, -10, "LOAD-" + str(i))
        stats = self.report()["current"]["measures"]
        self.assertEqual(
            (stats["flights"]["value"], stats["bookings"]["value"], stats["jobs"]["value"]),
            ("1", "2", "1"),
        )
        self.assertEqual(stats["first_kg"]["value"], "120.000")
        self.assertEqual(stats["first_pieces"]["value"], "12")
        self.assertEqual(stats["carried"]["value"], "1")
        result = self.ask("近30天实际承运票数按航司")["proof"]
        self.assertEqual(result["report"]["value"], "1")
        self.assertEqual(len(result["records"]), 1)
        self.assertIn("首程", result["records"][0]["note"])
        self.assertEqual(
            self.ask("Shipments flown by airline in the last 30 days", lang="en")["proof"][
                "report"
            ]["value"],
            "1",
        )

    def test_accepted_rejected_and_pending_request_times(self):
        self.setup_file()
        f = self.flight()
        a = self.book([f])
        self.act(a, "decline", dict(evidence="No space"))
        b = self.book([f], "REQ2")
        self.assertEqual(self.report("air")["current"]["measures"]["waiting"]["value"], "1")
        self.act(b, "accept", dict(evidence="Confirmed"))
        result = self.report("air")["current"]["measures"]
        self.assertEqual(result["response"]["n"], 2)
        self.assertEqual(result["confirmed"]["value"], "50.00")
        self.assertEqual(
            self.report(
                by="plan",
                from_on=str(timezone.localdate()),
                through=str(
                    timezone.localdate(self.base.replace(microsecond=0) + timedelta(days=3))
                ),
            )["current"]["count"],
            1,
        )

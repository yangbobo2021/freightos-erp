# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Carrier evidence, original confirmations and actual operation are independent clocks."""

from datetime import timedelta
from zoneinfo import ZoneInfo

from ops.air.models import AirBooking
from ops.models import Role, Shipment

from .air import AirCase
from .test_questions import Ask


class AirClocks(Ask, AirCase):
    def report(self, **kw):
        return self.call("get", "performance", dict(report="air", **kw))["current"]["measures"]

    def test_separate_documented_and_logged_times_require_a_response(self):
        self.setup_file()
        f = self.flight()
        d = self.book_data([f], applied_at=self.t(-19))
        for params in [
            dict(answered_at=self.t(-16)),
            dict(applied_at=self.t(1)),
            dict(recorded=True, confirmation="Email received", answered_at=self.t(-20)),
        ]:
            self.act(self.file, "request", dict(d, **params), 400)
        self.assertFalse(AirBooking.objects.exists())
        a = self.act(self.file, "request", d)
        self.assertIsNone(self.report()["time_coverage"]["value"])
        self.assertFalse(self.extra(a)["first_plan"])
        self.act(a, "timing", dict(answered_at=self.t(-16), evidence="Not answered"), 400)
        for stamp in (-22, 4):
            self.act(a, "decline", dict(answered_at=self.t(stamp), evidence="Carrier reply"), 400)
        self.assertEqual(self.extra(a)["state"], "requested")
        self.act(a, "decline", dict(answered_at=self.t(-16), evidence="Carrier reply"))
        self.assertFalse(self.extra(a)["first_plan"])
        b = self.book([f], "MAIL2", recorded=True, confirmation="Prior confirmation")
        m = self.report()
        self.assertEqual(m["confirmed"]["value"], "50.00")
        self.assertEqual(m["received"]["value"], "1")
        self.assertEqual(m["time_coverage"]["value"], "50.00")
        self.assertEqual(m["untimed"]["value"], "1")
        self.assertEqual(m["actual_response"], dict(value="3.00", n=1, sum="3", denominator="1"))
        self.assertEqual(m["response"]["n"], 1)
        self.assertIsNone(m["original_ontime"]["value"])
        self.assertEqual(self.report(by="answered")["orders"]["value"], "1")
        self.assertEqual(self.report(by="applied")["orders"]["value"], "1")
        for question, key, value, size in (
            ("近30天空运订舱平均实际响应时长按航司", "actual_response", "3.00", 1),
            ("近30天空运订舱平均回复登记用时", "response", m["response"]["value"], 1),
            ("近30天空运订舱响应时刻齐备率", "time_coverage", "50.00", 2),
            ("近30天空运订舱响应时刻不全", "untimed", "1", 1),
        ):
            with self.subTest(question=question):
                proof = self.ask(question)["proof"]
                metric = proof["report"]
                self.assertEqual((metric["metric"], metric["value"]), (key, value))
                self.assertEqual(len(proof["records"]), size)
                if size == 1:
                    self.assertEqual(
                        proof["records"][0]["to"], (b if key == "untimed" else a)["link"]
                    )
                self.assertIn(
                    "申请登记" if key == "response" else "实际申请", proof["records"][0]["note"]
                )
        english = self.ask("Air booking response time by airline in the last 30 days", lang="en")[
            "proof"
        ]
        self.assertEqual(english["report"]["value"], "3.00")
        self.assertIn("Actual first response", english["records"][0]["note"])
        initial = self.extra(b)["first_plan"]
        staff = self.member(Role.OPS)
        self.use(staff, self.workspace)
        dates = dict(applied_at=self.t(-14), answered_at=self.t(-8), evidence="Received original")
        self.act(b, "timing", dates)
        self.act(b, "timing", dates, 400)
        changed = dict(answered_at=self.t(-9), evidence="Verify scan")
        self.act(b, "timing", changed, 403)
        self.act(b, "timing", dict(changed, applied_at=None), 403)
        self.use(self.owner, self.workspace)
        self.act(b, "timing", changed)
        self.assertEqual(self.extra(b)["first_plan"], initial)
        self.assertIn("Received original", str(self.view(b)))
        self.assertIn("Verify scan", str(self.view(b)))
        self.assertEqual(
            AirBooking.objects.get(pk=b["id"]).history[-1]["previous"]["answered_at"],
            dates["answered_at"],
        )
        m = self.report()
        self.assertEqual(m["actual_response"], dict(value="4.00", n=2, sum="8", denominator="2"))
        self.assertEqual(m["time_coverage"]["value"], "100.00")
        q = self.ask("近30天空运订舱响应时长按实际申请日")["proof"]["report"]
        self.assertEqual(q["value"], "4.00")
        self.assertEqual(q["scope"]["by"], "applied")
        self.assertEqual(m["response"]["n"], 1)
        Shipment.objects.filter(pk=self.jobs[0]["id"]).update(stage="closed")
        self.act(b, "timing", dict(changed, answered_at=self.t(-8)), 400)

    def test_correction_cannot_follow_the_recorded_reply(self):
        self.setup_file()
        f = self.flight()
        a = self.book([f])
        self.act(a, "decline", dict(evidence="No room"))
        b = self.book([f], "E-2", recorded=True, confirmation="Previously received")
        reply = self.t(-4)
        event = AirBooking.objects.get(pk=a["id"]).history[-1]
        AirBooking.objects.filter(pk=a["id"]).update(
            history=[dict(event, at=reply)], created_at=self.t(-5)
        )
        AirBooking.objects.filter(pk=b["id"]).update(created_at=reply)
        for order in (a, b):
            for name in ("applied_at", "answered_at"):
                self.act(order, "timing", {name: self.t(-2), "evidence": "Cannot precede log"}, 400)
            self.act(
                order, "timing", dict(applied_at=self.t(-5), answered_at=reply, evidence="Archive")
            )
        self.assertEqual(self.report()["actual_response"]["value"], "1.00")

    def test_acceptance_near_midnight_and_original_plan_after_revision(self):
        self.setup_file()
        f = self.flight()
        office = ZoneInfo(self.workspace.time_zone)
        start = (self.base.astimezone(office) - timedelta(days=4)).replace(
            hour=23, minute=45, second=0
        )
        first = start + timedelta(minutes=50)
        a = self.book([f], applied_at=start.isoformat())
        self.act(
            a,
            "accept",
            dict(evidence="Carrier date", answered_at=(start - timedelta(minutes=1)).isoformat()),
            400,
        )
        self.act(a, "accept", dict(evidence="Carrier date", answered_at=first.isoformat()))
        initial = self.extra(a)["first_plan"]
        self.assertEqual([x["code"] for x in initial], ["PN001"])
        on_start = dict(from_on=str(start.date()), through=str(start.date()))
        on_reply = dict(from_on=str(first.date()), through=str(first.date()))
        self.assertEqual(self.report(by="applied", **on_start)["actual_response"]["value"], "0.83")
        self.assertIsNone(self.report(by="answered", **on_start)["actual_response"]["value"])
        self.assertEqual(self.report(by="answered", **on_reply)["actual_response"]["value"], "0.83")
        self.assertIsNone(self.report(by="created", **on_reply)["actual_response"]["value"])
        self.assertEqual(self.report()["flagged"]["value"], "0")
        change = self.act(
            f, "impact", dict(operation="reschedule", arrive=self.t(30), evidence="Notice")
        )["preview"]["options"][0]
        self.act(f, "apply", change["values"])
        self.assertTrue(self.extra(a)["review"])
        self.act(a, "check", dict(evidence="Checked schedule"))
        updated = self.report()
        self.assertEqual(updated["review"]["value"], "0")
        self.assertEqual(updated["flagged"]["value"], "1")
        self.assertEqual(self.extra(a)["first_plan"], initial)

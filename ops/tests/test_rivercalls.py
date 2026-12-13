# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils.dateparse import parse_datetime

from ops.models import Task
from ops.river.models import RiverCall, RiverVoyage

from .river import RiverCase


class QuayWindows(RiverCase):
    def setUp(self):
        super().setUp()
        self.route()

    def test_quay_shift_edges_and_conflicts(self):
        w = self.add("river-windows", self.dock(self.a, 1, 5))
        self.act(w, "review", self.accept, 400)
        for lo, hi in [(0, 5), (3, 6), (1, 5), (2, 3), (0, 6)]:
            self.add("river-windows", self.dock(self.a, lo, hi, "q1"), 400)
        self.window(self.a, 5, 7)
        self.window(self.a, 0, 1)
        self.window(self.a, 1, 5, "Q2")
        self.window(self.b, 1, 5)
        self.act(self.a, "retire", self.proof, 400)
        self.review(w)
        self.act(w, "withdraw", self.proof)
        self.window(self.a, 1, 5)
        self.assertEqual(
            5, self.call("get", "work/river-windows", {"terminal": self.a["id"]})["count"]
        )

    def test_constraints_and_non_container_capacity(self):
        self.add("river-windows", self.dock(self.b, 0, 1, setup=60), 400)
        self.add("river-windows", self.dock(self.b, moves_hour=0, kg_hour=0), 400)
        self.window(self.a, moves_hour=0)
        self.window(self.b)
        self.assertFalse(self.propose([self.a, self.b])["options"])
        x = self.reserve(
            [self.a, self.b],
            stops=[
                dict(terminal=self.a["id"], sail=0, loose="100000.001"),
                dict(terminal=self.b["id"], sail=60, loose=100000),
            ],
        )
        a, b = self.extra(x)["calls"]
        self.assertEqual(
            parse_datetime(a["end"]) - parse_datetime(a["start"]), timedelta(minutes=71)
        )
        self.assertEqual(
            parse_datetime(b["end"]) - parse_datetime(b["start"]), timedelta(minutes=70)
        )

    def test_directed_reorder_or_report_infeasibility(self):
        z = self.review(self.add("river-terminals", self.site("ZEE", "BEZEE")))
        for i, site in enumerate((self.a, self.c, self.b, z)):
            self.window(site, 3 * i, 3 * i + 1)
        args = [self.a, self.b, self.c, z]
        self.assertFalse(self.propose(args, h=0)["options"])
        links = [
            dict(a=1, b=3, minutes=120),
            dict(a=3, b=2, minutes=115),
            dict(a=2, b=4, minutes=120),
        ]
        x = self.reserve(args, h=0, paths=links)
        pattern = self.extra(x)["calls"]
        self.assertEqual(
            [p["terminal"] for p in pattern], [t["id"] for t in (self.a, self.c, self.b, z)]
        )
        self.assertEqual(sum(v["idle"] for v in pattern), 5)
        self.add("river-voyages", self.intent(args, h=0, paths=links * 2), 400, "plan")

    def test_wait_reduction_and_setup_buffer(self):
        self.window(self.a, -60, -49)
        self.window(self.b, -51, -49)
        r = self.reserve([self.a, self.b], policy="idle", buffer=15)
        a, b = self.extra(r)["calls"]
        self.assertEqual(b["idle"], 0)
        self.assertEqual(
            parse_datetime(b["end"]) - parse_datetime(a["start"]), timedelta(minutes=270)
        )
        self.act(r, "void", self.proof)
        self.assertFalse(self.propose([self.a, self.b], buffer=61)["options"])
        self.assertFalse(self.propose([self.a, self.b], latest=self.at(-51))["options"])

    def test_small_throughput_large_cargo_reports_no_option(self):
        self.window(self.a, kg_hour=1)
        self.window(self.c)
        p = self.propose(
            stops=[
                dict(terminal=self.a["id"], loose="999999999.999"),
                dict(terminal=self.c["id"], loose=2, sail=10),
            ]
        )
        self.assertFalse(p["options"])
        self.assertIn("RDM", p["notes"][-1]["text"][0])


class RiverRotations(RiverCase):
    def setUp(self):
        super().setUp()
        self.canal()

    def test_ticket_is_scoped_and_recalculated(self):
        p = self.propose()
        data = dict(p["options"][0]["values"], **self.proof)
        self.assertFalse(RiverVoyage.objects.exists())
        self.add("river-voyages", dict(data, snapshot="x" + data["snapshot"]), 400)
        self.party(self.lead)
        self.add("river-voyages", data, 400)
        self.party(ws=self.remote)
        self.add("river-voyages", data, 400)
        self.party()
        self.act(self.wb, "pause", self.proof)
        self.add("river-voyages", data, 400)
        self.act(self.wb, "resume", self.proof)
        self.add("river-voyages", data, 400)
        self.reserve()
        self.add("river-voyages", data, 400)
        self.assertEqual(RiverCall.objects.count(), 3)

    def test_shared_barge_blocks_different_contract_and_berth(self):
        other = self.craft("01124567", "tow")
        contract = self.review(self.add("river-sets", self.formation(other, self.barge)))
        self.window(self.a, berth="Q2")
        self.window(self.b, berth="Q2")
        x = self.reserve()
        y = self.reserve([self.a, self.b], "VOY-2", formation=contract["id"])
        self.assertEqual(self.extra(x)["calls"][-1]["end"], self.extra(y)["calls"][0]["start"])
        self.act(self.set, "retire", self.proof, 400)
        self.act(x, "void", self.proof)
        self.act(self.set, "retire", self.proof)
        z = self.reserve([self.a, self.b], "VOY-3", formation=contract["id"])
        self.assertEqual(self.extra(x)["calls"][0]["start"], self.extra(z)["calls"][0]["start"])

    def test_hold_followup_and_revalidation(self):
        r = self.reserve()
        self.act(self.wb, "withdraw", self.proof, 400)
        self.act(self.wb, "pause", self.proof)
        self.assertTrue(Task.objects.filter(work_link=r["link"], completed_at=None).exists())
        self.act(r, "request", self.receipt(-64), 400)
        self.act(self.wb, "resume", self.proof)
        self.assertFalse(Task.objects.filter(work_link=r["link"], completed_at=None).exists())
        self.act(self.motor, "hold", self.proof)
        self.act(r, "request", self.receipt(-64), 400)
        self.act(self.motor, "resume", self.proof)
        self.act(r, "request", self.receipt(-64))

    def test_confirm_each_call_matching_times_then_recall(self):
        r = self.reserve()
        self.act(r, "request", self.receipt(-58), 400)
        self.act(r, "request", self.receipt(-64))
        self.act(
            r,
            "reply",
            self.receipt(
                -63, seq=1, response="accept", visit="A1", start=self.at(-60), end=self.at(-58)
            ),
            400,
        )
        self.answer(r, 1, -62, visit="A1")
        self.assertEqual("requested", self.extra(r)["state"])
        self.answer(r, 3, -62)
        self.answer(r, 2, -62)
        self.assertEqual("booked", self.extra(r)["state"])
        self.assertEqual(1, self.call("get", "work/river-voyages", {"visit": "A1"})["count"])
        self.act(r, "recall", self.receipt(-64), 400)
        self.act(r, "recall", self.receipt(-61))
        self.act(r, "cancel", self.receipt(-60, seq=1, visit="WRONG"), 400)
        self.act(r, "cancel", self.receipt(-60, seq=1, visit="A1"))
        self.assertTrue(self.extra(r)["calls"][0]["held"])
        self.act(r, "void", self.proof, 400)

    def test_decline_holds_other_requests_until_final_receipt_then_new_revision(self):
        r = self.reserve()
        self.act(r, "request", self.receipt(-70))
        self.answer(r, 2, visit="BARR")
        self.act(r, "reply", self.receipt(-62, seq=1, response="reject"))
        self.assertEqual("recall", self.extra(r)["state"])
        self.act(r, "cancel", self.receipt(-63, seq=3), 400)
        self.act(r, "cancel", self.receipt(-61, seq=3))
        self.assertEqual(self.extra(self.wc)["bookings"], 1)
        self.act(r, "cancel", self.receipt(-61, seq=2, visit="BARR"))
        self.assertEqual(self.extra(self.wc)["bookings"], 0)
        self.assertEqual(self.extra(r)["state"], "released")
        self.assertFalse(Task.objects.filter(work_link=r["link"], completed_at=None).exists())
        self.assertTrue(self.form(r, "replan")["fields"])
        preview = self.act(r, "replan", self.intent(h=-50))["preview"]
        self.act(r, "amend", dict(preview["options"][0]["values"], **self.proof))
        self.assertEqual(self.extra(r)["revision"], 2)
        self.assertEqual(RiverCall.objects.filter(run_id=r["id"], held=False).count(), 3)
        self.assertEqual(RiverCall.objects.filter(run_id=r["id"], held=True).count(), 3)

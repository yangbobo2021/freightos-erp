# SPDX-FileCopyrightText: 2026 yangbobo2021
"""An open question, a task and actual flight evidence have distinct lifecycles."""

from datetime import timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from ops.air.models import Hop
from ops.air.timetable import overdue_proof
from ops.models import Brief, Task

from .air import GroundCase
from .test_station import StationCase


class ReceiptTests(GroundCase):
    def get_job(self, index=0):
        return self.call("get", f"shipments/{self.jobs[index]['id']}")

    def alerts(self, index=0):
        return [x for x in self.get_job(index)["followups"] if x["code"].startswith("air-proof-")]

    def plan(self):
        return self.create("briefs", dict(shipment=self.jobs[0]["id"], lang="en"))

    def enact(self, p, item, status=200):
        return self.call(
            "post", f"briefs/{p['id']}/execute", {"choice": item["key"]}, status, p["version"]
        )

    def result(self, p):
        return self.call("get", f"briefs/{p['id']}/results")["evidence"]["task"]

    def test_one_house_uplift_cannot_be_resolved_by_completing_a_task_or_an_unrelated_house(self):
        self.setup_file(2)
        self.review()
        self.review(self.allocations[1]["house"])
        early = self.flight("PN719", at=-32, eta=-16)
        later = self.flight("PN721", at=36, eta=50)
        order = self.history([early], allocations=self.allocations[:1])
        other = self.book([later], "Other", allocations=self.allocations[1:])
        self.act(other, "accept", dict(evidence="Other reference"))
        self.advance("booked", at=-43)
        self.packed(order)
        (accept,) = self.alerts()
        self.assertEqual(accept["title"][0], "核对航段收运凭据")
        self.assertFalse(self.alerts(1))
        self.receipt(order, "receive", -35)
        self.advance("loaded", at=-34)
        self.advance("cleared", at=-33)
        (uplift,) = self.alerts()
        self.assertIn("PN719", uplift["notes"])
        self.assertIn("CNPVG", uplift["notes"])
        self.assertIn("+0800", uplift["notes"])
        self.assertIn(self.jobs[0]["hbl"], uplift["notes"])
        self.assertNotIn("PN721", str(uplift))
        self.assertNotIn(self.jobs[1]["hbl"], str(uplift))
        self.assertEqual(uplift["title"], ["核对实际起飞凭据", "Check proof of uplift"])
        self.assertEqual(uplift["priority"], "high")
        self.assertFalse(
            {"cutoff", "departure", "arrival"} & {x["code"] for x in self.get_job()["followups"]}
        )
        p = self.plan()
        b = p["brief"]
        self.assertIn("verifying", b["draft"])
        for private in ("PN719", "ETD", "ETA", "Reference receive", order["number"]):
            self.assertNotIn(private, b["draft"])
        self.assertIsNone(b["scheduled"])
        self.assertEqual([x["key"] for x in b["actions"] if x["recommended"]], [uplift["key"]])
        self.assertFalse(Task.objects.exists())
        approved = self.enact(p, uplift)
        t = Task.objects.get()
        self.assertEqual(t.pk, approved["task"])
        self.assertEqual((t.shipment_id, t.source), (self.jobs[0]["id"], "issue-" + uplift["code"]))
        self.assertIn("PN719", t.notes)
        self.assertEqual(t.customer_draft["en"], b["draft"])
        self.assertEqual(self.alerts()[0]["task"], t.pk)
        self.assertFalse(self.alerts(1))
        self.call(
            "post",
            f"tasks/{t.pk}/complete",
            dict(resolution="Chased, awaiting reply"),
            200,
            t.version,
        )
        still = self.result(p)
        self.assertTrue(still["active"])
        self.assertIsNotNone(still["completed"])
        retry = self.plan()
        self.receipt(order, "depart", -32)
        self.assertFalse(self.result(p)["active"])
        self.enact(retry, uplift, 409)
        self.assertEqual(Task.objects.count(), 1)
        self.advance("departed", at=-32)
        (arrival,) = self.alerts()
        self.assertEqual(arrival["title"][0], "核对航段到达凭据")
        self.assertIn("DEFRA", arrival["notes"])
        self.assertIsNone(arrival["task"])
        self.assertNotEqual(arrival["code"], uplift["code"])
        self.receipt(order, "arrive", -16)
        self.assertFalse(self.alerts())
        self.assertFalse(self.alerts(1))
        self.use(self.owner, self.remote)
        self.call("get", f"briefs/{p['id']}/results", status=404)
        self.call("get", f"shipments/{self.jobs[0]['id']}", status=404)

    def test_monitor_the_first_open_sector_and_never_call_a_future_or_superseded_flight_late(self):
        self.setup_file(direct=True)
        self.review()
        legs = [
            self.flight("PN841", "PVG", "NRT", -38, -34),
            self.flight("PN842", "NRT", "FRA", -29, -13),
        ]
        order = self.history(legs)
        hops = list(Hop.objects.select_related("flight").order_by("sequence"))
        cutoff = hops[0].flight.cutoff
        self.assertIsNone(overdue_proof(hops, cutoff - timedelta(microseconds=1)))
        check = overdue_proof(hops, cutoff)
        self.assertEqual(check["hop"], hops[0].pk)
        self.assertEqual(
            check["at"], cutoff.astimezone(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M %z")
        )
        (first,) = self.alerts()
        self.assertIn("#1 PN841", first["notes"])
        self.assertNotIn("PN842", first["notes"])
        self.packed(order)
        self.receipt(order, "receive", -39)
        self.receipt(order, "depart", -38)
        self.receipt(order, "arrive", -34)
        self.assertFalse(self.alerts())
        self.receipt(order, "handover")
        (second,) = self.alerts()
        self.assertIn("#2 PN842", second["notes"])
        self.assertIn("+0900", second["notes"])
        self.assertNotIn("PN841", second["notes"])
        proposed = self.plan()
        values = self.act(legs[1], "impact", dict(operation="cancel", evidence="Cancelled sector"))[
            "preview"
        ]["options"][0]["values"]
        self.act(legs[1], "apply", values)
        self.assertFalse(self.alerts())
        self.assertEqual(self.get_job()["air_plan"]["phase"], "review")
        self.enact(proposed, second, 409)
        replacement = self.flight("PN843", "NRT", "FRA", 12, 27)
        self.act(
            order,
            "replace",
            dict(flights=[dict(flight=replacement["id"])], evidence="Connection approved"),
        )
        self.assertFalse(self.alerts())
        self.assertEqual(
            [h["code"] for h in self.get_job()["air_plan"]["batches"][0]["flights"]],
            ["PN841", "PN843"],
        )

    def test_service_analysis_rechecks_the_live_batch_before_creating_a_followup(self):
        self.route["direction"] = "import"
        self.setup_file()
        self.review()
        flight = self.flight("PN901", at=-80, eta=-56)
        order = self.history([flight])
        self.advance("booked", at=-96)
        self.packed(order)
        self.receipt(order, "receive", -82)
        self.receipt(order, "depart", -80)
        self.advance("departed", at=-80)
        question = self.call("post", "assist", dict(question="HAWB PF1A 什么时候到？"))
        self.assertIn("核对航段到达凭据", str(question))
        self.assertIn("PN901", str(question))
        self.assertNotIn("ETA ", str(question["proof"]["rows"]))
        path = "performance/followups"

        def analyze():
            report = self.call(
                "get",
                "performance",
                dict(report="service", metric="missing_arr", include="positive"),
            )
            data = dict(
                scope=report["scope"] | report["selection"], digest=report["digest"], lang="zh"
            )
            review = self.call("post", path, data)
            (row,) = review["rows"]
            return dict(data, ticket=review["ticket"]), row

        data, row = analyze()
        (gap,) = self.alerts()
        self.assertEqual(row["action"]["code"], gap["code"])
        self.assertEqual(row["state"], "ready")
        self.assertEqual(row["flags"], ["missing_arr"])
        self.assertIn("PN901", row["action"]["notes"])
        self.assertFalse(Brief.objects.exists() or Task.objects.exists())
        request = dict(
            data,
            checked=True,
            reason="Carrier report not yet received",
            items=[dict(shipment=row["shipment"], choice=row["action"]["key"])],
        )
        key = str(uuid4())
        self.receipt(order, "arrive", -56)
        self.call("post", path + "/confirm", request, 409, HTTP_IDEMPOTENCY_KEY=key)
        self.assertFalse(Brief.objects.exists() or Task.objects.exists())
        data, updated = analyze()
        self.assertEqual(updated["action"]["code"], "arrival")
        self.assertFalse(self.alerts())
        request.update(
            data, items=[dict(shipment=row["shipment"], choice=updated["action"]["key"])]
        )
        response = self.call(
            "post", path + "/confirm", request, 201, HTTP_IDEMPOTENCY_KEY=str(uuid4())
        )
        self.assertEqual(
            response["created"][0]["task"], Task.objects.get(source="issue-arrival").pk
        )

    def test_two_due_batches_share_a_house_but_keep_reference_quantity_and_task_separate(self):
        self.setup_file()
        self.review()
        one = dict(self.allocations[0], pieces=5, weight="50", volume="0.5")
        two = dict(one, pieces=7, weight="70", volume="0.7")
        first = self.history([self.flight("PN131", at=-45, eta=-32)], "Part A", allocations=[one])
        other = self.history([self.flight("PN132", at=-31, eta=-18)], "Part B", allocations=[two])
        self.advance("booked", at=-52)
        a, b = self.alerts()
        self.assertIn("5 pcs", a["notes"])
        self.assertIn("PN131", a["notes"])
        self.assertIn(first["number"], a["notes"])
        self.assertNotIn(other["number"], a["notes"])
        self.assertIn("7 pcs", b["notes"])
        self.assertIn("PN132", b["notes"])
        self.assertIn(other["number"], b["notes"])
        self.assertNotEqual(a["code"], b["code"])
        p = self.plan()
        executed = self.enact(p, a)
        remaining, assigned = self.alerts()
        self.assertEqual((assigned["code"], assigned["task"]), (a["code"], executed["task"]))
        self.assertEqual(remaining["code"], b["code"])
        self.assertIsNone(remaining["task"])
        p2 = self.plan()
        self.assertEqual([x["key"] for x in p2["brief"]["actions"] if x["recommended"]], [b["key"]])
        self.enact(p2, b)
        self.assertEqual(Task.objects.count(), 2)
        self.packed(first)
        self.receipt(first, "receive", -46)
        self.assertFalse(self.result(p)["active"])
        self.assertTrue(self.result(p2)["active"])
        self.assertIsNone(self.result(p)["completed"])
        current, unchanged = self.alerts()
        self.assertIn("PN131", current["notes"])
        self.assertIn("PN132", unchanged["notes"])
        self.assertIsNone(current["task"])
        self.assertEqual(unchanged["task"], self.result(p2)["id"])


class ReissuedEvidenceTests(StationCase):
    def test_reissued_ground_receipt_at_the_same_time_invalidates_the_first_plan(self):
        self.inbound()
        self.review()
        self.handle("station", -18, evidence="Acceptance 11")
        j = self.jobs[0]["id"]
        plan = self.create("briefs", dict(shipment=j))
        (a,) = [c for c in plan["brief"]["actions"] if c["code"].startswith("air-proof-depart")]
        self.handle("withdraw", evidence="Wrong signatory")
        self.handle("station", -18, evidence="Replacement 22")
        refreshed = self.call("get", f"shipments/{j}")
        (b,) = [x for x in refreshed["followups"] if x["code"] == a["code"]]
        self.assertEqual(a["notes"], b["notes"])
        self.assertNotEqual(a["key"], b["key"])
        changes = self.call("get", f"briefs/{plan['id']}/changes")
        self.assertEqual(changes["status"], "expired")
        self.assertIn("flight", [row["kind"] for row in changes["rows"]])
        self.call(
            "post", f"briefs/{plan['id']}/execute", dict(choice=a["key"]), 409, plan["version"]
        )
        self.assertFalse(Task.objects.filter(source="issue-" + a["code"]).exists())

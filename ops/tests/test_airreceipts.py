# SPDX-FileCopyrightText: 2026 yangbobo2021
"""An open question, a task and actual flight evidence have distinct lifecycles."""

from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from ops.air.models import GroundReceipt, Hop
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
        hop = Hop.objects.get(booking_id=order["id"], flight_id=early["id"])

        def verify_due(kind, offset, airport, zone):
            expected = self.base + timedelta(hours=offset)
            stamp = expected.astimezone(ZoneInfo(zone)).strftime("%Y-%m-%d %H:%M %z")
            for instant, due in [(expected - timedelta(microseconds=1), False), (expected, True)]:
                with patch("django.utils.timezone.now", return_value=instant):
                    current = self.get_job()
                (batch,) = current["air_plan"]["batches"]
                self.assertEqual(batch["id"], order["id"])
                proof = batch["proof"]
                actions = [a for a in current["followups"] if a["code"].startswith("air-proof-")]
                if not due:
                    self.assertIsNone(proof)
                    self.assertEqual(actions, [])
                    continue
                self.assertIsNotNone(proof)
                self.assertEqual(
                    (
                        proof["kind"],
                        proof["hop"],
                        proof["flight"],
                        proof["code"],
                        proof["airport"],
                        proof["at"],
                    ),
                    (kind, hop.pk, early["id"], "PN719", airport, stamp),
                )
                self.assertEqual([a["code"] for a in actions], [f"air-proof-{kind}-{hop.pk}"])
                for value in (airport, stamp, "PN719", self.jobs[0]["hbl"]):
                    self.assertIn(value, actions[0]["notes"])

        verify_due("depart", -32, "CNPVG", "Asia/Shanghai")
        (uplift,) = self.alerts()
        self.assertIn("PN719", uplift["notes"])
        self.assertIn("CNPVG", uplift["notes"])
        expected = (self.base - timedelta(hours=32)).astimezone(ZoneInfo("Asia/Shanghai"))
        self.assertIn(expected.strftime("%Y-%m-%d %H:%M %z"), uplift["notes"])
        self.assertEqual(uplift["code"], f"air-proof-depart-{hop.pk}")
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
        verify_due("arrive", -16, "DEFRA", "Europe/Berlin")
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
        transfer = self.call("get", f"shipments/{self.jobs[0]['id']}/air-trace")
        inbound, onward = transfer["batches"][0]["sectors"]
        self.assertEqual(
            (inbound["code"], inbound["tally"]["pieces"], inbound["final"]), ("PN841", 12, False)
        )
        self.assertEqual((onward["code"], onward["tally"], onward["final"]), ("PN842", None, True))
        self.assertIsNone(transfer["totals"]["received"])
        self.assertIsNone(transfer["totals"]["recorded"])
        self.assertEqual(transfer["totals"]["untallied"], 12)
        (second,) = self.alerts()
        self.assertIn("#2 PN842", second["notes"])
        deadline = (self.base - timedelta(hours=30)).astimezone(ZoneInfo("Asia/Tokyo"))
        self.assertIn(deadline.strftime("%Y-%m-%d %H:%M %z"), second["notes"])
        self.assertEqual(second["code"], f"air-proof-accept-{hops[1].pk}")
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
        job = self.get_job()
        self.assertFalse([x for x in job["followups"] if x["code"].startswith("air-proof-")])
        first, last = job["air_plan"]["batches"][0]["flights"]
        self.assertEqual(
            (first["id"], first["code"], first["handling"]), (legs[0]["id"], "PN841", "completed")
        )
        self.assertEqual(
            (last["id"], last["code"], last["handling"]), (replacement["id"], "PN843", "planned")
        )
        self.assertEqual((last["departed"], last["arrived"]), (None, None))
        hops[0].refresh_from_db()
        self.assertTrue(hops[0].active)
        self.assertEqual(hops[0].booking_id, order["id"])
        self.assertEqual(hops[0].flight_id, legs[0]["id"])
        self.assertEqual(hops[0].state, "completed")
        self.assertEqual(hops[0].depart, self.base - timedelta(hours=38))
        self.assertEqual(hops[0].arrive, self.base - timedelta(hours=34))
        self.assertEqual((hops[0].lift, hops[0].receipt), ("Reference depart", "Reference arrive"))
        for field, at in [("departed", -38), ("arrived", -34)]:
            self.assertEqual(datetime.fromisoformat(first[field]), self.base + timedelta(hours=at))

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
        hop = Hop.objects.get(booking_id=order["id"], flight_id=flight["id"])
        job = self.jobs[0]["id"]
        self.assertEqual(row["shipment"], job)
        for instruction in (gap, row["action"]):
            self.assertEqual(instruction["code"], f"air-proof-arrive-{hop.pk}")
            self.assertIn(order["number"], instruction["notes"])
            self.assertIn("DEFRA", instruction["notes"])
            self.assertIn("PN901", instruction["notes"])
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
        self.assertEqual(updated["shipment"], job)
        self.assertEqual(updated["action"]["code"], "arrival")
        self.assertFalse(self.alerts())
        request.update(
            data, items=[dict(shipment=row["shipment"], choice=updated["action"]["key"])]
        )
        response = self.call(
            "post", path + "/confirm", request, 201, HTTP_IDEMPOTENCY_KEY=str(uuid4())
        )
        (created,) = response["created"]
        task = Task.objects.get()
        self.assertEqual(task.pk, created["task"])
        self.assertEqual((task.shipment_id, task.source), (job, "issue-arrival"))
        self.assertIsNone(task.completed_at)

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
        second = self.enact(p2, b)
        self.assertNotEqual(executed["task"], second["task"])

        def check_tasks():
            self.assertEqual(Task.objects.count(), 2)
            for batch, result, alert, name in [
                (first, executed, a, "PN131"),
                (other, second, b, "PN132"),
            ]:
                hop = Hop.objects.get(booking_id=batch["id"], flight__code=name)
                self.assertEqual(alert["code"], f"air-proof-accept-{hop.pk}")
                task = Task.objects.get(pk=result["task"])
                self.assertEqual(
                    (task.source, task.shipment_id), ("issue-" + alert["code"], self.jobs[0]["id"])
                )
                self.assertIn(batch["number"], task.notes)
                self.assertIn(name, task.notes)
                self.assertIsNone(task.completed_at)

        check_tasks()
        self.packed(first)
        self.receipt(first, "receive", -46)
        self.assertFalse(self.result(p)["active"])
        self.assertTrue(self.result(p2)["active"])
        self.assertIsNone(self.result(p)["completed"])
        current, unchanged = self.alerts()
        self.assertIn("PN131", current["notes"])
        self.assertIn("PN132", unchanged["notes"])
        self.assertIsNone(current["task"])
        self.assertEqual((unchanged["task"], unchanged["code"]), (second["task"], b["code"]))
        self.assertEqual(self.result(p2)["id"], second["task"])
        self.assertEqual(self.result(p)["id"], executed["task"])
        check_tasks()


class ReissuedEvidenceTests(StationCase):
    def test_reissued_ground_receipt_at_the_same_time_invalidates_the_first_plan(self):
        self.inbound()
        self.review()
        self.handle("station", -18, evidence="Acceptance 11")
        j = self.jobs[0]["id"]
        hop = Hop.objects.get(flight__code="PN201")
        original = GroundReceipt.objects.get(hop=hop)
        accepted = self.base - timedelta(hours=18)
        self.assertEqual(
            (original.reference, original.accepted, original.withdrawn),
            ("Acceptance 11", accepted, None),
        )
        plan = self.create("briefs", dict(shipment=j))
        (a,) = [c for c in plan["brief"]["actions"] if c["code"].startswith("air-proof-depart")]
        self.handle("withdraw", evidence="Wrong signatory")
        self.handle("station", -18, evidence="Replacement 22")
        refreshed = self.call("get", f"shipments/{j}")
        (b,) = [x for x in refreshed["followups"] if x["code"] == a["code"]]
        original.refresh_from_db()
        self.assertIsNotNone(original.withdrawn)
        self.assertEqual(original.reversal, "Wrong signatory")
        self.assertEqual(
            (original.hop_id, original.accepted, original.reference),
            (hop.pk, accepted, "Acceptance 11"),
        )
        new = GroundReceipt.objects.get(hop=hop, withdrawn=None)
        self.assertEqual(GroundReceipt.objects.count(), 2)
        self.assertNotEqual(original.pk, new.pk)
        self.assertEqual((new.reference, new.accepted), ("Replacement 22", accepted))
        hop.refresh_from_db()
        self.assertEqual((hop.acceptance, hop.accepted), ("Replacement 22", accepted))
        for alert in (a, b):
            self.assertEqual(alert["code"], f"air-proof-depart-{hop.pk}")
            self.assertIn(hop.booking.number, alert["notes"])
            self.assertIn("PN201", alert["notes"])
        self.assertEqual(a["notes"], b["notes"])
        self.assertNotEqual(a["key"], b["key"])
        changes = self.call("get", f"briefs/{plan['id']}/changes")
        self.assertEqual(changes["status"], "expired")
        self.assertIn("flight", [row["kind"] for row in changes["rows"]])

        def tasks():
            return list(
                Task.objects.filter(shipment_id=j)
                .order_by("pk")
                .values_list("pk", "source", "completed_at")
            )

        before = tasks()
        self.call(
            "post", f"briefs/{plan['id']}/execute", dict(choice=a["key"]), 409, plan["version"]
        )
        self.assertEqual(tasks(), before)
        self.assertFalse(Task.objects.filter(source="issue-" + a["code"]).exists())

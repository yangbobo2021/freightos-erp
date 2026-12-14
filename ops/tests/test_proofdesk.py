# SPDX-FileCopyrightText: 2026 yangbobo2021
"""The live desk and its action must refer to the same house and sector."""

from django.db import connection
from django.test.utils import CaptureQueriesContext

from ops.air.models import Hop
from ops.models import Brief, Role, Task

from .air import GroundCase
from .test_agenda import Agenda


class AirProofDesk(Agenda, GroundCase):
    def inbound(self, n=1):
        self.route.update(direction="import", origin="DEFRA", destination="CNPVG")
        self.setup_file(n)
        for row in self.allocations:
            self.review(row["house"])

    def live(self, **query):
        return [r for r in self.actions(group="air", **query) if r["kind"] == "air-proof"]

    def test_two_batches_follow_the_selected_house_and_hop_after_chasing_or_actual_arrival(self):
        self.inbound()
        a = dict(self.allocations[0], pieces=5, weight="50", volume="0.5")
        b = dict(a, pieces=7, weight="70", volume="0.7")
        first = self.history([self.flight("PN51", "FRA", "PVG", -94, -76)], "One", allocations=[a])
        second = self.history([self.flight("PN52", "FRA", "PVG", -62, -41)], "Two", allocations=[b])
        self.advance("booked", at=-120)
        for batch, at in [(first, -94), (second, -62)]:
            self.packed(batch)
            self.receipt(batch, "receive", at - 1)
            self.receipt(batch, "depart", at)
        self.advance("departed", at=-62)
        job = self.jobs[0]
        rows = self.actions(group="air", q=job["number"])
        self.assertCountEqual([r["kind"] for r in rows], ["air-proof", "air-proof"])
        self.assertEqual(len({r["key"] for r in rows}), 2)
        for order, flight, n in [(first, "PN51", 5), (second, "PN52", 7)]:
            (row,) = self.live(q=job["hbl"] + " " + flight)
            hop = Hop.objects.get(booking_id=order["id"])
            self.assertEqual(row["focus"], f"air-proof-arrive-{hop.pk}")
            self.assertEqual(row["booking"], dict(number=order["number"], path=order["link"]))
            self.assertEqual(row["path"], f"/shipments/{job['id']}")
            self.assertEqual(row["proposal"], dict(shipment=job["id"]))
            self.assertIn(f"{n} pcs", row["why"][1])
            self.assertIn(flight, row["why"][0])
            self.assertEqual(row["window"], "late")
        self.assertFalse(Task.objects.exists() or Brief.objects.exists())
        p = self.create("briefs", dict(**row["proposal"], lang="en"))
        self.assertEqual([r["plan"]["id"] for r in self.live()], [p["id"], p["id"]])
        (selected,) = [v for v in p["brief"]["actions"] if v["code"] == row["focus"]]
        self.assertIn("PN52", selected["notes"])
        action = self.call(
            "post",
            f"briefs/{p['id']}/execute",
            dict(choice=selected["key"], reason="Prioritize second consignee request"),
            200,
            p["version"],
        )
        task = Task.objects.get(pk=action["task"])
        self.assertEqual((task.source, task.shipment_id), ("issue-" + row["focus"], job["id"]))
        (tracked,) = self.live(q="PN52")
        self.assertNotIn("proposal", tracked)
        self.assertEqual(tracked["task"]["id"], task.pk)
        self.assertEqual([r["key"] for r in self.actions(q=task.number)], [tracked["key"]])
        self.assertNotIn("task", self.live(q="PN51")[0])
        self.call(
            "post",
            f"tasks/{task.pk}/complete",
            dict(resolution="Contacted agent"),
            200,
            task.version,
        )
        (still_due,) = self.live(q="PN52")
        self.assertEqual(still_due["key"], tracked["key"])
        self.assertNotIn("task", still_due)
        self.assertEqual(still_due["proposal"], dict(shipment=job["id"]))
        self.receipt(second, "arrive", -41)
        (left,) = self.live()
        self.assertIn("PN51", left["refs"])
        self.assertFalse(self.actions(group="air", q=job["number"] + " PN52"))
        self.receipt(first, "arrive", -76)
        self.assertFalse(self.live())
        self.assertEqual([r["kind"] for r in self.actions(q=job["number"], group="air")], ["eta"])

    def test_shared_flight_restricts_handling_and_keeps_tasks_distinct_across_houses(self):
        self.inbound(2)
        order = self.history([self.flight("PN71", "FRA", "PVG", -44, -26)])
        for job in self.jobs:
            self.advance("booked", job, at=-48)
        first, other = self.jobs
        with CaptureQueriesContext(connection) as sql:
            rows = self.live(q="PN71")
        self.assertCountEqual([r["shipment"] for r in rows], [first["id"], other["id"]])
        self.assertEqual(len({r["focus"] for r in rows}), 1)
        self.assertEqual(len({r["key"] for r in rows}), 2)
        self.assertEqual(sum(q["sql"].startswith('SELECT "ops_airload".') for q in sql), 1)
        p = self.create("briefs", dict(shipment=first["id"]))
        (c,) = [v for v in p["brief"]["actions"] if v["code"] == rows[0]["focus"]]
        action = self.call(
            "post", f"briefs/{p['id']}/execute", dict(choice=c["key"]), 200, p["version"]
        )
        self.assertEqual(self.live(q=first["hbl"])[0]["task"]["id"], action["task"])
        self.assertNotIn("task", self.live(q=other["hbl"])[0])
        self.use(self.member(Role.SERVICE), self.workspace)
        (contact,) = self.live(q=other["hbl"])
        self.assertNotIn("booking", contact)
        self.assertEqual(contact["proposal"]["shipment"], other["id"])
        self.use(self.member(Role.WAREHOUSE), self.workspace)
        self.assertEqual(self.live(), [])
        (ground,) = [r for r in self.actions(group="air") if r["kind"] == "air"]
        self.assertEqual(ground["path"], order["link"])
        self.use(self.owner, self.remote)
        self.assertFalse(self.actions(q="PN71"))
        self.use(self.owner, self.workspace)
        self.packed(order)
        self.receipt(order, "receive", -45)
        self.assertEqual(len(self.live()), 2)
        for row in self.live():
            self.assertIn("air-proof-depart", row["focus"])
            self.assertNotIn("task", row)
        (old,) = self.actions(q=Task.objects.get().number)
        self.assertEqual((old["kind"], old["id"]), ("task", action["task"]))

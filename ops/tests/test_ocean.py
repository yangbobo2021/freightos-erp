# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import Role, Task
from ops.sea.models import CarrierRequest, SeaPart

from .sea import SeaCase


class BookingTests(SeaCase):
    def test_co_load_proposals_exclude_cutoff_and_full_capacity_and_recheck_versions(self):
        r = self.booking(relation="outbound", partner=self.other["id"], max_volume=10)
        a = self.job(4)
        b = self.job(6)
        single = self.job(9)
        self.job(3, ready_on=self.date(2))
        self.job(2, origin="CNNGB")
        self.job(3, category="valuable")

        def planning():
            return self.act(r, "plan", {})["preview"]

        plan = planning()
        self.assertTrue(plan["notes"])
        self.assertFalse(SeaPart.objects.exists())
        options = [opt["values"] for opt in plan["options"]]
        choices = [{x["shipment"] for x in o["items"]} for o in options]
        self.assertIn({a["id"], b["id"]}, choices)
        self.assertIn({single["id"]}, choices)
        preview = options[choices.index({a["id"], b["id"]})]
        self.patch(a, packages=6)
        self.act(r, "attach", dict(preview, evidence="Old plan"), 409)
        self.assertFalse(SeaPart.objects.exists())
        self.attach(r, a, single, code=400)
        self.attach(r, a, b)
        self.attach(r, single, code=400)
        current = self.extra(r)
        self.assertEqual(current["total"]["packages"], 12)
        self.assertEqual(current["total"]["weight"], "500")
        self.assertEqual(current["total"]["volume"], "10")
        self.assertEqual(
            self.call("get", "work/ocean-bookings", {"customer": self.owner_org["id"]})["count"], 1
        )
        self.assertIsNone(self.refresh(single)["consol"])
        self.assertEqual(self.refresh(b)["consol"], self.service["id"])
        self.advance(a, "cancelled", 400)
        self.act(r, "withdraw", dict(evidence="Alternate route"))
        self.assertIsNone(self.refresh(a)["consol"])
        self.assertFalse(SeaPart.objects.filter(active=True).exists())

    def test_actual_application_amendment_confirmation_and_schedule_reconciliation(self):
        r = self.booking()
        j = self.job()
        self.attach(r, j)
        self.request(r)
        self.assertTrue(Task.objects.filter(managed=True, completed_at=None).exists())
        self.advance(j, "booked", 400)
        self.response(r, "change")
        self.assertEqual(self.extra(r)["state"], "change")
        self.act(
            r, "resize", dict(slots=1, max_weight=1200, max_volume=25, evidence="Different space")
        )
        self.request(r, at=self.when(-23))
        self.response(r, "accept", 400, at=self.when(-25))
        self.response(r, "accept", at=self.when(-22), reference="OBC-7")
        self.assertEqual(CarrierRequest.objects.count(), 2)
        self.assertFalse(Task.objects.filter(managed=True, completed_at=None).exists())
        self.assertEqual(self.refresh(j)["booking"], "OBC-7")
        self.patch(j, 400, booking="bypass")
        self.patch(j, 400, volume=17)
        self.patch(j, 400, consol=None)
        payload = dict(
            consol=self.service["id"], notice=f"ETD: {self.date(4)} ETA: {self.date(16)}"
        )
        preview = self.call("post", "schedule/preview", payload, version=1)
        self.create("schedule", dict(payload, signature=preview["signature"]), version=1)
        self.assertTrue(self.extra(r)["changed"])
        self.advance(j, "booked", 400)
        self.use(self.member(Role.OPS), self.workspace)
        self.act(r, "reconcile", dict(evidence="Late reply"), 403)
        self.use(self.owner, self.workspace)
        self.act(r, "reconcile", dict(evidence="Carrier update"))
        self.advance(j, "booked")
        self.assertFalse(self.extra(r)["changed"])

    def test_master_exclusivity_and_preexisting_assignments(self):
        a = self.job(5, consol=self.service["id"])
        b = self.job(5, consol=self.service["id"])
        direct = self.job(direct=True, hbl="")
        r = self.booking()
        self.attach(r, a)
        self.request(r, 400)
        self.attach(r, direct, code=400)
        self.patch(a, 400, consol=None)
        self.attach(r, b)
        self.request(r)
        self.response(r, "reject", reference="")
        self.assertEqual(self.extra(r)["state"], "rejected")
        self.assertEqual(self.refresh(a)["consol"], self.service["id"])
        self.assertFalse(SeaPart.objects.filter(active=True).exists())
        self.assertEqual(len(self.extra(r)["references"]), 0)
        self.use(self.owner, self.remote)
        self.call("get", r["link"][1:], status=404)
        self.assertEqual(self.call("get", "work/ocean-bookings")["count"], 0)

    def test_import_full_container_for_forwarder_cancel_after_booking(self):
        self.lane.update(direction="import")
        self.service = self.sailing()
        self.add("ocean-bookings", self.params(relation="inbound"), 400)
        self.add("ocean-bookings", self.params(service="loose", equipment="40HQ"), 400)
        j = self.job(7, equipment="20GP", direct=True, hbl="", quantity=2)
        own = self.job(2, equipment="20GP")
        r = self.booking(
            relation="inbound",
            partner=self.other["id"],
            service="fcl",
            slots=2,
            customer=self.owner_org["id"],
        )

        def check_job(job, stage, master, reference):
            result = self.refresh(job)
            self.assertEqual(
                (result["id"], result["stage"], result["consol"], result["booking"]),
                (job["id"], stage, master, reference),
            )

        one_slot = self.job(1, equipment="20GP", direct=True, hbl="")
        single = self.job(2, equipment="20GP")
        two_slots = self.job(3, equipment="20GP", quantity=2)
        # Two non-direct houses may share a booking, up to its slot count.
        for left, right in ((one_slot, own), (two_slots, own), (j, own)):
            self.attach(r, left, right, code=400)
            self.assertFalse(SeaPart.objects.filter(booking_id=r["id"]).exists())
            for entry in (left, right):
                check_job(entry, "draft", None, "")
        self.attach(r, single, own)
        self.assertEqual(self.extra(r)["total"]["slots"], 2)
        parts = list(SeaPart.objects.filter(booking_id=r["id"], active=True))
        self.assertCountEqual([v.shipment_id for v in parts], [single["id"], own["id"]])
        for part in parts:
            self.act(r, "detach", dict(part=part.pk, evidence="Verify direct booking"))
        self.attach(r, j)
        self.request(r)
        self.response(r, reference="Booked direct")
        self.advance(j, "booked")
        check_job(j, "booked", self.service["id"], "Booked direct")
        self.advance(j, "cancelled", 400)
        self.act(r, "cancel", dict(at=self.when(-3), evidence="Shipment postponed"))
        self.response(r, "reject", at=self.when(-2))
        self.assertEqual(self.extra(r)["state"], "confirmed")
        check_job(j, "booked", self.service["id"], "Booked direct")
        self.act(r, "cancel", dict(at=self.when(-1), evidence="Cancel routing"))
        self.response(r, "accept", at=self.when())
        self.assertEqual(self.extra(r)["state"], "cancelled")
        check_job(j, "draft", None, "")
        self.assertFalse(SeaPart.objects.filter(booking_id=r["id"], active=True).exists())

        service = self.sailing()
        first = self.job(3, booking="Original 7", consol=service["id"])
        second = self.job(4)
        pair = self.booking(
            consol=service["id"],
            relation="inbound",
            partner=self.other["id"],
            max_weight=350,
            max_volume=7,
        )
        heavy = self.job(3, weight="150.001")
        bulky = self.job(3, volume="3.001")
        excess = self.job(1)
        for group in ((heavy, second), (bulky, second), (first, second, excess)):
            self.attach(pair, *group, code=400)
            self.assertFalse(SeaPart.objects.filter(booking_id=pair["id"]).exists())
            for entry in group:
                if entry != first:
                    check_job(entry, "draft", None, "")
            check_job(first, "draft", service["id"], "Original 7")
        self.attach(pair, first, second)
        self.request(pair)
        self.response(pair, reference="Confirmed pair")
        for job in (first, second):
            self.advance(job, "booked")
        self.act(pair, "cancel", dict(at=self.when(-3), evidence="Try cancellation"))
        self.response(pair, "reject", at=self.when(-2))
        self.assertEqual(self.extra(pair)["state"], "confirmed")
        for job in (first, second):
            saved = self.refresh(job)
            self.assertEqual(
                (saved["stage"], saved["booking"], saved["consol"]),
                ("booked", "Confirmed pair", service["id"]),
            )
        self.assertEqual(SeaPart.objects.filter(booking_id=pair["id"], active=True).count(), 2)
        self.act(pair, "cancel", dict(at=self.when(-1), evidence="Release pair"))
        self.response(pair, "accept", at=self.when())
        self.assertEqual(self.extra(pair)["state"], "cancelled")
        for job, prior, master in [(first, "Original 7", service["id"]), (second, "", None)]:
            saved = self.refresh(job)
            self.assertEqual(
                (saved["stage"], saved["booking"], saved["consol"]), ("draft", prior, master)
            )
            link = SeaPart.objects.get(booking_id=pair["id"], shipment_id=job["id"])
            self.assertEqual(
                (link.active, link.linked, link.previous_ref), (False, master is None, prior)
            )

    def test_non_containerized_specific_account_and_explicit_timing_exception(self):
        j = self.job(5, volume=0, equipment="BULK", ready_on=self.date(3))
        r = self.booking(equipment="BULK", customer=self.owner_org["id"], service="loose")
        self.attach(r, j, code=400)
        self.attach(r, j, variance="Carrier late gate approval")
        self.request(r, 400)
        self.request(r, variance="Gate authority")
        self.response(r)
        self.assertEqual(self.extra(r)["state"], "confirmed")

    def test_backlog_search_respects_assignee_and_reaches_late_tasks_in_busy_workspaces(self):
        r = self.booking()
        j = self.job()
        self.attach(r, j)
        self.request(r)
        original = Task.objects.get(managed=True, work_link=r["link"])
        Task.objects.bulk_create(
            [
                Task(
                    workspace=self.workspace,
                    number=f"T-CHECK-{i:03d}",
                    title="Before this booking",
                    shipment_id=j["id"],
                    managed=True,
                    work_link=r["link"] if i >= 65 else "/work/ocean-bookings/9999999",
                    priority="high" if i % 2 == 0 else "normal",
                    due_on=self.date(-1),
                )
                for i in range(90)
            ]
        )

        def search(**kw):
            return self.call("get", "studio/backlog", kw)

        top = self.call("get", "studio")["queue"]
        self.assertEqual(len([x for x in top if x["type"] == "operation"]), 8)
        self.assertNotIn(original.pk, [x["id"] for x in top])
        first = search()
        self.assertEqual(len(first["queue"]), 12)
        self.assertTrue(all(x["priority"] == "high" for x in first["queue"]))
        second = search(after=first["next"])
        third = search(after=second["next"])
        self.assertFalse(third["next"])
        self.assertEqual(
            len({x["id"] for rows in [first, second, third] for x in rows["queue"]}), 26
        )
        self.assertEqual(third["queue"][-1]["id"], original.pk)
        self.assertEqual(search(q=j["number"])["queue"], search(q="T-CHECK")["queue"])
        self.assertEqual(search(q=r["number"])["queue"], search(mine="1")["queue"])
        self.assertEqual(search(mine="1")["queue"][0]["link"], r["link"])
        self.call("get", "studio/backlog", dict(mine="1", after=first["next"]), 400)
        self.response(r)
        self.assertFalse(search(q=r["number"])["queue"])
        self.use(self.member(Role.MANAGER), self.workspace)
        self.call("get", "studio/backlog", dict(after=first["next"]), 400)
        self.use(self.member(Role.VIEWER), self.workspace)
        self.call("get", "studio/backlog", status=403)
        self.use(self.owner, self.remote)
        self.assertFalse(search()["queue"])

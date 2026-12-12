# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from uuid import uuid4

from django.utils import timezone

from ops.models import Audit, Consol, Milestone, Shipment, Stage, Task

from .base import BusinessCase


class ScheduleTests(BusinessCase):
    def setUp(self):
        super().setUp()
        self.customer = self.create("customers", {"name": "Maple Co."})
        self.sailing = self.create(
            "consols",
            dict(
                origin="CNSHA",
                destination="NLRTM",
                carrier="Cloud",
                vessel="Cloud Breeze",
                voyage="112W",
                mbl="MB123",
                cutoff=self.day(1),
                etd=self.day(3),
                eta=self.day(27),
            ),
        )
        self.job_data = dict(
            customer=self.customer["id"],
            origin="CNSHA",
            destination="NLRTM",
            quantity=1,
            equipment="20GP",
            consol=self.sailing["id"],
            notes="KEEP INTERNAL",
        )
        self.one = self.create("shipments", self.job_data)
        self.two = self.create("shipments", self.job_data)
        self.payload = {
            "consol": self.sailing["id"],
            "notice": f"MBL: MB123\n截关：{self.day(3)}\nRevised ETD {self.day(5)} ETA: {self.day(29)}\nInternal note",
        }
        self.preview = "schedule/preview"

    def day(self, n):
        return str(timezone.localdate() + timedelta(days=n))

    def test_preview_effect_confirm_replay_and_replacement(self):
        preview = self.call("post", self.preview, self.payload, version=1)
        self.assertEqual(len(preview["jobs"]), 2)
        self.assertEqual(preview["changes"]["etd"]["days"], 2)
        self.assertEqual(preview["changes"]["eta"]["after"], self.day(29))
        self.assertFalse(Task.objects.exists())
        self.assertEqual(Consol.objects.get().version, 1)
        self.call("post", "schedule", self.payload, 409, 1)
        args = dict(self.payload, signature=preview["signature"])
        key = str(uuid4())
        result = self.create("schedule", args, version=1, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(result, self.create("schedule", args, version=1, HTTP_IDEMPOTENCY_KEY=key))
        self.assertEqual(len(result["tasks"]), 2)
        self.assertEqual(Task.objects.count(), 2)
        self.call("patch", f"shipments/{self.one['id']}", {"consol": None}, 400, 1)
        self.call("patch", f"consols/{self.sailing['id']}", {"vessel": "Other"}, 400, 2)
        self.assertEqual(Audit.objects.filter(action="schedule_change").count(), 2)
        self.assertEqual(Milestone.objects.count(), 0)
        self.assertEqual(str(Consol.objects.get().eta), self.day(29))
        task = self.call("get", f"tasks/{result['tasks'][0]['id']}")
        self.assertIn(self.one["number"], task["customer_draft"]["en"])
        self.assertNotIn(self.two["number"], task["customer_draft"]["en"])
        self.assertNotIn("INTERNAL", str(task["customer_draft"]).upper())
        self.call(
            "post", f"tasks/{task['id']}/complete", {"resolution": "Notified via phone"}, version=1
        )
        later = dict(self.payload, notice=f"预计到港改期为 {self.day(30)}")
        again = self.call("post", self.preview, later, version=2)
        self.assertEqual(len(again["replaces"]), 1)
        self.create("schedule", dict(later, signature=again["signature"]), version=2)
        self.assertEqual(Task.objects.filter(completed_at=None).count(), 2)
        self.assertEqual(Task.objects.filter(resolution__contains="Superseded").count(), 1)
        self.assertEqual(Task.objects.get(pk=task["id"]).resolution, "Notified via phone")
        rows = self.call("get", "schedule", {"consol": self.sailing["id"]})
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["notice"], later["notice"])

    def test_preview_bound_to_current_jobs_and_actor(self):
        preview = self.call("post", self.preview, self.payload, version=1)
        args = dict(self.payload, signature=preview["signature"])
        self.use(self.member("ops"), self.workspace)
        self.call("post", "schedule", args, 409, 1)
        self.use(self.owner, self.workspace)
        self.create("shipments", self.job_data)
        self.call("post", "schedule", args, 409, 1)
        self.assertFalse(Task.objects.exists())
        self.assertEqual(Consol.objects.get().version, 1)
        self.use(self.member("sales"), self.workspace)
        self.call("post", self.preview, self.payload, 403, 1)
        self.call("post", "schedule", args, 403, 1)
        self.use(self.owner, self.remote)
        self.call("post", self.preview, self.payload, 404, 1)
        self.call("get", "schedule", {"consol": self.sailing["id"]}, 404)

    def test_dates_references_and_recorded_milestones(self):
        path = f"consols/{self.sailing['id']}"
        self.call("patch", path, {"eta": self.day(28)}, 400, 1)
        for text in (
            f"MBL: other123\nETA {self.day(29)}",
            "ETA 2028-02-31",
            f"ETA: {self.day(27)} → {self.day(29)}",
            "No dates given",
            f"截关 {self.day(6)}",
        ):
            self.call("post", self.preview, dict(self.payload, notice=text), 400, 1)
        update = dict(
            self.payload,
            notice=f"ETA: {self.day(27)} → {self.day(29)}",
            manual={"eta": self.day(29)},
        )
        preview = self.call("post", self.preview, update, version=1)
        self.assertTrue(preview["changes"]["eta"]["manual"])
        Shipment.objects.filter(pk=self.one["id"]).update(stage=Stage.DEPARTED)
        self.call("post", self.preview, self.payload, 400, 1)
        self.call("post", self.preview, update, version=1)
        Shipment.objects.filter(pk=self.one["id"]).update(stage=Stage.ARRIVED)
        self.call("post", self.preview, update, 400, 1)

# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.test import override_settings
from django.utils import timezone

from ops.assistant import ProviderError
from ops.dialogue.models import WorkThread, WorkTurn
from ops.models import Audit, Membership, Task

from .test_billing import BillCase


class Conversations(BillCase):
    def ref(self, key=0):
        return dict(kind="shipments", id=self.jobs[key]["id"])

    def start(self, **kw):
        values = dict(
            scope="task",
            title="Rotterdam import",
            steps=["Check", "Prepare", "Approve"],
            step=1,
            view=dict(
                kind="shipments",
                route="/shipments",
                filters=dict(mode="ocean"),
                selected=[self.ref(), self.ref(1)],
            ),
            draft={"question": "Who is handling this?", "note": "Internal notes only"},
        )
        return self.create("threads", {**values, **kw})

    def thread(self, item, status=200):
        return self.call("get", "threads/" + item["uid"], status=status)

    def edit(self, item, changes, status=200, **extra):
        return self.call(
            "patch", "threads/" + item["uid"], changes, status, item["version"], **extra
        )

    def test_four_scopes_restore_across_devices_and_preserve_observed_values(self):
        for scope in ("global", "view", "record", "task"):
            work = self.start(scope=scope)
            self.assertEqual(self.thread(work)["scope"], scope)
        self.assertEqual(
            len(
                self.call("get", "threads", dict(kind="shipments", target=self.jobs[1]["id"]))[
                    "results"
                ]
            ),
            4,
        )
        key = str(uuid4())
        old = self.thread(work)
        new = self.edit(work, dict(step=2, draft={"note": "On desktop"}), HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(
            new,
            self.edit(work, dict(step=2, draft={"note": "On desktop"}), HTTP_IDEMPOTENCY_KEY=key),
        )
        self.edit(old, dict(step=0), 409)
        job = self.jobs[1]
        self.call(
            "patch",
            f"shipments/{job['id']}",
            dict(reference="PO-Corrected"),
            version=job["version"],
        )
        self.use(self.owner, self.workspace)
        restored = self.thread(work)
        self.assertEqual(restored["steps"], work["steps"])
        self.assertEqual(restored["draft"]["note"], "On desktop")
        self.assertEqual(restored["view"]["filters"], {"mode": "ocean"})
        self.assertEqual(restored["step"], 2)
        change = next(v for v in restored["references"] if v["id"] == job["id"])
        self.assertEqual(change["then"]["reference"], "PO-02")
        self.assertEqual(change["current"]["reference"], "PO-Corrected")
        self.assertTrue(change["changed"])
        self.assertTrue(change["seal"])
        self.assertEqual(len(self.call("get", f"evidence/shipments/{job['id']}")["threads"]), 4)
        self.use(self.peer, self.workspace)
        self.thread(work, 404)
        self.assertFalse(self.call("get", f"evidence/shipments/{job['id']}")["threads"])
        self.use(self.owner, self.remote)
        self.thread(work, 404)

    def test_report_continuation_reauthorizes_and_recomputes_after_one_hour(self):
        self.charge()
        key = str(uuid4())
        data = dict(
            question=self.jobs[0]["number"] + " 账单未结多少？",
            work={"scope": "record", "view": {"selected": [self.ref()]}},
        )
        result = self.call("post", "assist", data, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(self.call("post", "assist", data, HTTP_IDEMPOTENCY_KEY=key), result)
        self.assertEqual(WorkTurn.objects.count(), 1)
        self.assertIn("165.78", result["answer"])
        self.charge(direction="AP", amount="49.23")
        item = result["work"]
        future = timezone.now() + timedelta(hours=2)
        with patch("time.time", return_value=future.timestamp()):
            again = self.call(
                "post",
                "assist",
                dict(question="只看应付", work=dict(thread=item["uid"])),
                version=item["version"],
            )
        self.assertIn("49.23", again["answer"])
        self.assertNotIn("165.78", again["answer"])
        thread = self.thread(item)
        self.assertEqual(len(thread["turns"]), 2)
        self.assertIn("165.78", thread["turns"][0]["answer"]["answer"])
        Membership.objects.filter(user=self.owner, workspace=self.workspace).update(
            version=2, role="ops"
        )
        self.thread(item, 404)
        self.call("post", "assist", data, status=404, HTTP_IDEMPOTENCY_KEY=key)
        self.assertFalse(self.call("get", "threads")["results"])

    def test_selective_transfer_reprojects_and_closes_the_old_grant(self):
        price = self.charge()
        work = self.start(
            view=dict(selected=[self.ref(), dict(kind="charges", id=price["charge"])])
        )
        user = self.member("ops")
        member = Membership.objects.get(user=user)

        def transfer(refs, status):
            return self.call(
                "post",
                "threads/" + work["uid"] + "/transfer",
                dict(
                    role="ops",
                    recipient=member.pk,
                    version=member.version,
                    note="Please check the ETA",
                    selected=refs,
                ),
                status,
                work["version"],
            )

        transfer(work["view"]["selected"], 403)
        transfer([self.ref(1)], 403)
        transfer([self.ref()], 200)
        self.thread(work, 404)
        self.use(user, self.workspace)
        item = self.thread(work)
        self.assertEqual(item["title"], "Please check the ETA")
        self.assertEqual(len(item["turns"]), 1)
        self.assertEqual(item["turns"][0]["kind"], "handoff")
        self.assertEqual(item["draft"], {})
        self.assertNotIn("Internal notes", str(item))
        self.assertNotIn("165.78", str(item))
        self.assertFalse(
            self.call("get", "threads", dict(kind="shipments", target=self.jobs[1]["id"]))[
                "results"
            ]
        )

    def test_edited_task_draft_requires_a_new_preview_then_traces_execution(self):
        item = self.start()
        data = dict(
            action="tasks.create",
            channel="ai",
            arguments=dict(
                title="Verify freight", shipment=self.jobs[0]["id"], due_on=str(self.today)
            ),
        )
        path = "threads/" + item["uid"] + "/preview"

        def execute(proposal, status):
            return self.call(
                "post",
                "actions/" + proposal["uid"],
                dict(confirm=True, fingerprint=proposal["fingerprint"]),
                status,
            )

        initial = self.create(path, data, version=item["version"])
        self.assertFalse(Task.objects.exists())
        data["arguments"]["title"] = "Validate customs handover"
        edited = self.edit(
            initial["work"], dict(draft=dict(action=data["action"], arguments=data["arguments"]))
        )
        execute(initial["proposal"], 409)
        latest = self.create(path, data, version=edited["version"])
        receipt = execute(latest["proposal"], 200)
        self.assertEqual(receipt, execute(latest["proposal"], 200))
        self.assertEqual(Task.objects.get().title, "Validate customs handover")
        refreshed = self.thread(item)
        self.assertIsNone(refreshed["proposal"])
        self.assertEqual(refreshed["step"], 2)
        self.assertEqual(refreshed["turns"][-1]["operation"], receipt["operation"])
        trail = self.call("get", f"evidence/tasks/{Task.objects.get().pk}")
        self.assertEqual(trail["selected"]["context"]["thread"], item["uid"])
        self.assertEqual(trail["threads"][0]["uid"], item["uid"])
        self.assertEqual(WorkThread.objects.count(), 1)

    def test_other_selected_record_changes_on_a_second_device_block_confirmation(self):
        work = self.start()
        data = dict(
            action="tasks.create",
            channel="human",
            arguments=dict(
                title="Check shared sailing", shipment=self.jobs[0]["id"], due_on=str(self.today)
            ),
        )
        path = "threads/" + work["uid"] + "/preview"
        proposal = self.create(path, data, version=work["version"])
        plan = proposal["proposal"]
        api = "actions/" + plan["uid"]
        self.assertFalse(self.call("get", api)["sources_changed"])
        moved = self.edit(proposal["work"], dict(view={"route": "/tasks", "selected": []}))
        self.assertFalse(self.call("get", api)["sources_changed"])
        second = self.jobs[1]
        self.call(
            "patch",
            f"shipments/{second['id']}",
            {"reference": "New consignee PO"},
            200,
            second["version"],
        )
        self.assertTrue(self.call("get", api)["sources_changed"])
        self.call("post", api, dict(confirm=True, fingerprint=plan["fingerprint"]), 409)
        self.assertFalse(Task.objects.exists())
        self.assertEqual(self.thread(work)["version"], moved["version"])
        self.call("post", api, dict(cancel=True, reason="Review second file"), 200)
        refresh = self.thread(work)
        self.assertIsNone(refresh["proposal"])
        latest = self.create(path, data, version=refresh["version"])["proposal"]
        # The selected row is no longer on screen. The linked shipment still matters.
        first = self.jobs[0]
        self.call(
            "patch", f"shipments/{first['id']}", {"reference": "New jobs"}, 200, first["version"]
        )
        self.call(
            "post",
            "actions/" + latest["uid"],
            dict(confirm=True, fingerprint=latest["fingerprint"]),
            409,
        )
        self.assertFalse(Task.objects.exists())

    @override_settings(OPENAI_API_KEY="test")
    def test_remote_failure_explicit_local_fallback_keeps_model_statistics_separate(self):
        self.workspace.ai_enabled = True
        self.workspace.save()
        with patch("ops.assistant.model_response", side_effect=ProviderError()):
            result = self.call(
                "post",
                "assist",
                dict(
                    question="工作概览",
                    lang="en",
                    mode="openai",
                    work={"scope": "global", "fallback": True},
                ),
            )
        self.assertTrue(result["degraded"])
        self.assertEqual(result["mode"], "local")
        self.assertEqual(Audit.objects.filter(action="model_request").count(), 1)
        self.assertEqual(WorkTurn.objects.count(), 1)
        self.assertNotIn("model_request", str(self.thread(result["work"])))

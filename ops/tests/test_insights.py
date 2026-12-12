# SPDX-FileCopyrightText: 2026 yangbobo2021
from unittest.mock import patch

import httpx
from django.test import override_settings

from ops.models import Audit, Shipment
from ops.training import populate

from .base import BusinessCase


class InsightsTests(BusinessCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.workspace.training = True
        cls.workspace.save()
        populate(cls.workspace, cls.owner)

    def test_decisions_search_metrics_and_local_assistant(self):
        data = self.call("get", "overview")
        self.assertEqual(data["active"], 34)
        self.assertGreater(data["sea"], 0)
        self.assertGreater(data["attention"], 5)
        self.assertEqual(data["mail"], 3)
        issues = self.call("get", "decisions")
        mismatch = next(x for x in issues["results"] if x["kind"] == "mismatch")
        self.assertEqual([i["field"] for i in mismatch["issues"]], ["packages"])
        job_id = mismatch["id"]
        body = self.call("post", "assist", {"shipment": job_id, "question": "单证核对"})
        self.assertIn("1300", body["answer"])
        self.assertIn("1228", body["answer"])
        self.assertEqual(body["mode"], "local")
        jobs = self.call("get", "shipments", {"q": mismatch["number"]})
        self.assertEqual(jobs["count"], 1)
        self.assertIn("margin", self.call("get", "analytics")["all"]["USD"])
        search = self.call("get", "search", {"q": mismatch["number"]})
        self.assertEqual(search[0]["id"], job_id)
        self.use(self.owner, self.remote)
        self.assertEqual(self.call("get", "overview")["active"], 0)
        self.call("post", "assist", {"shipment": job_id, "question": "状态"}, 404)
        self.assertEqual(self.call("get", "search", {"q": mismatch["number"]}), [])

    @override_settings(OPENAI_API_KEY="unused-in-contract-tests")
    def test_external_model_requires_opt_in_and_preserves_business_data(self):
        job = Shipment.objects.first()
        payload = {"mode": "openai", "shipment": job.pk, "question": "summarize"}
        self.call("post", "assist", payload, 403)
        self.call("post", "team", {"action": "ai", "active": True})
        with patch("ops.assistant.httpx.post") as post:
            request = httpx.Request("POST", "https://api.openai.com/v1/responses")
            post.return_value = httpx.Response(
                200,
                json={
                    "status": "completed",
                    "output": [
                        {
                            "type": "message",
                            "content": [{"type": "output_text", "text": "Draft response"}],
                        }
                    ],
                },
                request=request,
            )
            result = self.call("post", "assist", payload)
            self.assertEqual(result["answer"], "Draft response")
            self.assertFalse(post.call_args.kwargs["json"]["store"])
            self.assertTrue(Audit.objects.filter(action="model_answer").exists())
            post.return_value = httpx.Response(200, json={"status": "incomplete"}, request=request)
            self.call("post", "assist", payload, 502)
            post.return_value = httpx.Response(503, request=request)
            self.call("post", "assist", payload, 502)
        self.assertEqual(Shipment.objects.get(pk=job.pk).version, job.version)
        self.use(self.member("viewer"), self.workspace)
        self.call("post", "assist", payload, 403)

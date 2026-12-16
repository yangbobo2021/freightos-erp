# SPDX-FileCopyrightText: 2026 yangbobo2021
import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.test import override_settings
from django.utils import timezone

from ops.models import Audit
from ops.quality.models import JobEffort
from ops.quality.usage import accept, observe

from .base import BusinessCase
from .test_actions import Act
from .test_billing import BillCase
from .test_results import EvaluationSetup

RATE = json.dumps(
    {
        "test-response-v1": dict(
            edition="2026Q4", currency="USD", input="1.5", cached="0.15", output="4"
        )
    }
)
RESPONSE = dict(
    status="completed",
    model="test-response-v1",
    usage=dict(
        input_tokens=1000,
        input_tokens_details=dict(cached_tokens=400),
        output_tokens=70,
        total_tokens=1070,
    ),
    output=[dict(type="message", content=[dict(type="output_text", text='{"items":[]}')])],
)


@override_settings(OPENAI_API_KEY="test-only", OPENAI_MODEL="fixture", MODEL_TARIFFS=RATE)
class Metering(BusinessCase):
    @patch("ops.assistant.httpx.post")
    def test_simulated_usage_only_actual_payload_policy(self, send):
        self.call("post", "team", dict(action="ai", active=True))
        prompt = "Private shipment 75-KBB"
        payload = dict(text=prompt, use_model=True)
        send.return_value.json.return_value = RESPONSE
        self.call("post", "studio/read", payload)
        send.return_value.json.return_value = {"status": "incomplete", "error": prompt}
        self.call("post", "studio/read", payload, 502)
        log = list(Audit.objects.filter(action="model_result").order_by("pk"))
        self.assertNotIn(prompt, str([e.changes for e in log]))
        self.assertEqual(len(log), 2)
        self.assertGreaterEqual(log[0].changes["elapsed_ms"], 0)
        self.assertNotIn("estimate", log[1].changes)
        self.assertEqual(log[0].changes["usage"]["cached"], 400)
        self.assertEqual(Decimal(log[0].changes["estimate"]["amount"]), Decimal("0.00124"))
        with override_settings(MODEL_TARIFFS="{}"):
            data = self.call("get", "quality")
            self.assertNotIn(prompt, str(data))
            self.assertEqual(sum(x["uncosted"] for x in data["usage"]), 1)
            self.assertEqual(data["usage"][0]["latency"]["n"], 1)
            self.assertEqual(data["usage"][0]["tokens"]["input"], 1000)
            self.assertEqual(data["usage"][0]["estimates"][0]["edition"], "2026Q4")
            self.assertEqual(data["usage"][0]["served"], "test-response-v1")
            self.assertEqual(data["usage"][0]["uncosted"], 0)
            self.assertIsNone(data["usage"][1]["served"])
            self.assertIsNone(data["usage"][1]["tokens"]["input"])
            self.assertEqual(data["usage"][1]["estimates"], [])
            self.assertEqual(data["usage"][1]["uncosted"], 1)
            self.assertIsNone(data["effort"]["mean_minutes"])
        self.assertEqual(len(data["usage"]), 2)
        self.use(self.member("ops"), self.workspace)
        self.call("get", "quality", status=403)
        self.use(self.owner, self.remote)
        self.assertEqual(self.call("get", "quality")["usage"], [])

    @patch("ops.assistant.httpx.post")
    def test_usage_groups_have_their_own_order_even_with_missing_model_receipts(self, send):
        self.call("post", "team", dict(action="ai", active=True))
        for model in [None, "test-response-v1", "b-response", None, "test-response-v1"]:
            send.return_value.json.return_value = (
                dict(RESPONSE, model=model) if model else {"status": "incomplete"}
            )
            self.call(
                "post",
                "studio/read",
                dict(text="Synthetic job details", use_model=True),
                200 if model else 502,
            )
        usage = self.call("get", "quality")["usage"]
        self.assertEqual([x["served"] for x in usage], ["b-response", "test-response-v1", None])
        self.assertEqual([x["total"] for x in usage], [1, 2, 2])
        self.assertEqual([x["tokens"]["input"] for x in usage], [1000, 2000, None])
        self.assertEqual([x["priced"] for x in usage], [0, 2, 0])
        self.assertEqual([x["uncosted"] for x in usage], [1, 0, 2])
        self.assertEqual(Decimal(usage[1]["estimates"][0]["amount"]), Decimal("0.00248"))

    def test_price_and_duration_are_independent_of_missing_usage(self):
        for usage in (
            None,
            {},
            dict(input_tokens=False, output_tokens=0),
            dict(input_tokens=10, output_tokens=0),
            dict(input_tokens=10, output_tokens=5, input_tokens_details={"cached_tokens": 12}),
            dict(
                input_tokens=10,
                output_tokens=5,
                input_tokens_details={"cached_tokens": 0, "cache_write_tokens": 5},
            ),
        ):
            with observe() as result:
                accept(dict(RESPONSE, usage=usage))
            self.assertNotIn("estimate", result)
            self.assertIn("elapsed_ms", result)
        with override_settings(MODEL_TARIFFS="bad"):
            with observe() as result:
                accept(RESPONSE)
            self.assertIn("usage", result)
            self.assertNotIn("estimate", result)


class Effort(Act, BillCase):
    def effort(self, minutes=18, **kw):
        return dict(
            dict(
                process="documents",
                assisted=True,
                worked_on=str(self.today),
                minutes=minutes,
                basis="Corrected packing list",
                reference=str(uuid4()),
            ),
            **kw,
        )

    def test_effort_requires_human_confirmation_no_duplicate_and_versioned_correction(self):
        job = self.jobs[0]
        payload = self.effort()
        path = "shipments/" + str(job["id"]) + "/effort"
        plan = self.preview("shipments.effort", job, payload, channel="human")
        self.assertFalse(JobEffort.objects.exists())
        self.assertIn("minutes", plan["impact"][0]["changes"])
        result = self.confirm(plan)
        self.assertEqual(result, self.confirm(plan))
        self.assertEqual(JobEffort.objects.count(), 1)
        self.call("post", path, payload, 409, job["version"])
        self.call("post", path, self.effort(1440), 400, job["version"])
        another = self.call("post", path, self.effort(15, assisted=False), version=job["version"])
        self.call("post", path, self.effort(2), 409, 0)
        self.call(
            "post",
            path,
            self.effort(2, worked_on=str(self.today + timedelta(days=1))),
            400,
            job["version"],
        )
        peer = self.member("ops")
        self.use(peer, self.workspace)
        self.assertEqual(self.call("get", path)["rows"], [])
        amend = dict(entry=another["id"], revision=1, reason="Duplicate time")
        self.call("post", path + "/void", amend, 403, job["version"])
        self.call("get", "evidence/job-effort/" + str(another["id"]), status=404)
        self.call("post", path, self.effort(3), version=job["version"])
        self.use(self.owner, self.workspace)
        self.assertEqual(self.call("get", path)["minutes"], 36)
        self.assertEqual(self.call("get", "quality")["effort"]["mean_minutes"], "36.00")
        self.call("post", path + "/void", amend, version=job["version"])
        self.call("post", path + "/void", amend, 409, job["version"])
        second = self.jobs[1]
        self.call(
            "post",
            "shipments/" + str(second["id"]) + "/effort",
            self.effort(9, assisted=False),
            version=1,
        )
        report = self.call("get", "quality")
        self.assertEqual(report["effort"]["entries"], 3)
        self.assertEqual(report["effort"]["assisted"], 21)
        self.assertEqual(report["effort"]["mean_minutes"], "15.00")
        self.assertEqual(report["actions"][0]["executed"], 1)
        self.assertEqual(report["effort"]["voided"], 1)
        self.use(self.member("auditor"), self.workspace)
        self.assertEqual(self.call("get", "quality")["effort"]["count"], 2)
        self.call("post", path, self.effort(), 403, job["version"])
        self.call("get", "quality", dict(end=str(timezone.localdate() + timedelta(days=2))), 400)


class MeasuredOutcome(EvaluationSetup, BusinessCase):
    def test_decision_denominators_stay_in_sync(self):
        first = self.request_plan()
        plan = self.request_plan(strategy="speed")
        self.assertTrue(any(a.get("recommended") for a in plan["brief"]["actions"]))
        self.execute(first)
        self.call(
            "post", f"briefs/{plan['id']}/decline", dict(reason="No space"), version=plan["version"]
        )
        data = self.call("get", "quality")
        metrics = self.call("get", "performance", dict(report="advice"))["current"]
        self.assertEqual(
            data["outcomes"]["adoption"]["total"], metrics["measures"]["adoption"]["n"]
        )
        self.assertEqual(data["outcomes"]["adoption"], dict(value="50.00", n=1, total=2))
        self.assertEqual(data["outcomes"]["conversion"], dict(value="0.00", n=0, total=1))
        self.assertIsNone(data["outcomes"]["on_time"]["value"])
        self.assertEqual(data["usage"], [])

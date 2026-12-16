# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One protected request stays visible even when a proposal never reaches the operator."""

from datetime import UTC, datetime, timedelta
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.test import override_settings
from django.utils import timezone
from openpyxl import load_workbook

from ops.assistant import ProviderError
from ops.models import Audit, InstanceEvent, Membership, Role

from . import test_questions as questions
from .base import BusinessCase
from .test_podmail import AnnotatedMail
from .test_profit import values

SECRET = "A private booking question 7023"
ANSWER = "Keep this off the activity report"
MODEL = "offline-model-contract-4"


@override_settings(OPENAI_API_KEY="fixture-credential", OPENAI_MODEL=MODEL)
class InvocationLog(questions.Ask, BusinessCase):
    def setUp(self):
        super().setUp()
        channel = patch("ops.assistant.model_response")
        self.model = channel.start()
        self.addCleanup(channel.stop)
        self.model.return_value = {"items": []}
        self.payload = {"text": SECRET, "use_model": True}

    def ready(self):
        self.call("post", "team", {"action": "ai", "active": True})

    def read(self, status=200):
        return self.call("post", "studio/read", self.payload, status)

    def logs(self):
        return Audit.objects.filter(action="model_request", workspace=self.workspace).order_by("pk")

    def outcomes(self):
        return Audit.objects.filter(action="model_result", workspace=self.workspace).order_by("pk")

    def report(self, **kw):
        return self.call("get", "performance", dict(report="modeluse", **kw))

    def test_only_transmitted_requests_are_logged_before_provider_with_no_raw_values(self):
        self.read(403)
        self.ready()
        self.call("post", "studio/read", {"text": SECRET}, 403)
        self.call("post", "studio/read", {"text": "", "use_model": True}, 400)
        self.ask("本月票量")
        self.model.assert_not_called()
        self.assertFalse(self.logs().exists() or self.outcomes().exists())
        seen = []

        def gateway(*a, **kw):
            request = self.logs().get()
            self.assertFalse(self.outcomes().exists())
            seen.append(request.pk)
            self.assertEqual(a[1], {"source": SECRET})
            return {"items": []}

        self.model.side_effect = gateway
        self.read()
        self.model.assert_called_once()
        entry = self.logs().get()
        self.assertEqual(seen, [entry.pk])
        self.assertEqual(
            (entry.resource, entry.target, entry.user_id),
            ("workspace", self.workspace.pk, self.owner.pk),
        )
        self.assertEqual(
            (entry.changes["purpose"], entry.changes["scope"], entry.changes["model"]),
            ("instruction", "pasted", MODEL),
        )
        self.assertEqual(
            entry.changes["member"],
            Membership.objects.get(user=self.owner, workspace=self.workspace).pk,
        )
        result = self.outcomes().get()
        self.assertEqual(
            (result.resource, result.target, result.changes["status"]),
            ("audit", entry.pk, "returned"),
        )
        self.assertNotIn(SECRET, str([entry.changes, result.changes]))
        self.assertNotIn("fixture-credential", str([entry.changes, result.changes]))
        detail = self.call("get", f"audit/{entry.pk}")["model_call"]
        self.assertEqual(self.call("get", f"audit/{result.pk}")["model_call"], detail)
        self.assertEqual(
            (detail["id"], detail["actor"], detail["status"], detail["model"]),
            (entry.pk, self.owner.username, "响应通过核对|Response validated", MODEL),
        )
        self.assertNotIn(SECRET, str(detail))

    def test_unavailable_invalid_and_role_revoked_record_outcomes_without_an_adoptable_answer(self):
        self.ready()
        self.model.side_effect = ProviderError()
        self.read(502)
        self.model.side_effect = None
        self.model.return_value = {"items": "not valid"}
        self.read(502)

        def revoked(*a, **kw):
            Membership.objects.filter(workspace=self.workspace, user=self.owner).update(
                active=False
            )
            return {"items": []}

        self.model.side_effect = revoked
        self.read(403)
        self.assertEqual(self.model.call_count, 3)
        self.assertFalse(Audit.objects.filter(action="brief_extract").exists())
        self.assertEqual(
            [(e.target, e.changes["status"]) for e in self.outcomes()],
            list(
                zip(
                    self.logs().values_list("pk", flat=True),
                    ["failed", "failed", "restricted"],
                    strict=True,
                )
            ),
        )

    def test_service_pause_leaves_one_unresolved_attempt_without_post_pause_writes(self):
        self.ready()
        seen = []

        def pause(*a, **kw):
            InstanceEvent.objects.create(
                state="paused", ticket=uuid4(), evidence="planned pause", basis={}
            )
            seen.append(Audit.objects.count())
            return {"items": []}

        self.model.side_effect = pause
        self.read(503)
        self.assertEqual(self.logs().count(), 1)
        self.assertFalse(self.outcomes().exists())
        self.assertEqual(seen, [Audit.objects.count()])
        InstanceEvent.objects.create(state="active", ticket=uuid4(), evidence="reopen", basis={})
        amounts = values(self.report())
        self.assertEqual(
            (amounts["requests"], amounts["pending"], amounts["response_rate"]), ("1", "1", None)
        )

    def test_office_day_and_workbook_reconcile_independent_requests_without_exposing_input(self):
        self.ready()
        self.read()
        self.model.side_effect = ProviderError()
        self.read(502)
        self.model.side_effect = None
        self.model.return_value = ANSWER
        result = self.ask("工作概览", mode="openai")
        self.assertEqual(result["answer"], ANSWER)
        self.model.return_value = dict(metric="volume.jobs", group="mode")
        self.ask("本月运营报表有多少出运业务", mode="openai")
        events = list(self.logs())
        self.assertEqual(
            [e.changes["purpose"] for e in events],
            ["instruction", "instruction", "answer", "metric"],
        )
        self.assertEqual(
            [e.changes["scope"] for e in events], ["pasted", "pasted", "overview", "question"]
        )
        self.assertEqual(len(self.outcomes()), 4)
        first, failed, _, _ = events
        report = self.report()
        data = values(report)
        self.assertEqual(
            [
                data[x]
                for x in (
                    "requests",
                    "returned",
                    "failed",
                    "pending",
                    "restricted",
                    "stale",
                    "response_rate",
                )
            ],
            ["4", "3", "1", "0", "0", "0", "75.00"],
        )
        self.assertEqual(
            [r["href"] for r in self.report(f_model_status="failed")["results"]],
            [f"/audit/{failed.pk}"],
        )
        self.assertEqual(
            values(self.report(f_model_purpose="instruction"))["response_rate"], "50.00"
        )
        self.assertEqual(values(self.report(f_model_scope="question"))["requests"], "1")
        local = ZoneInfo("Asia/Shanghai")
        day = timezone.localdate(timezone=local) - timedelta(days=10)
        start = datetime.combine(day, datetime.min.time(), local).astimezone(UTC)
        self.logs().filter(pk=first.pk).update(created_at=start - timedelta(microseconds=1))
        self.logs().filter(pk=failed.pk).update(created_at=start)
        raw = self.report(from_on=day, through=day)
        self.assertEqual((values(raw)["failed"], values(raw, "previous")["returned"]), ("1", "1"))
        self.assertEqual(raw["results"][0]["day"], str(day))
        self.use(self.member(Role.AUDITOR), self.workspace)
        raw = self.report(f_model_status="failed")
        params = dict(
            **raw["scope"], **raw["selection"], export="xlsx", lang="en", digest=raw["digest"]
        )
        result = self.client.get("/api/performance/", params)
        self.assertEqual(result.status_code, 200)
        book = load_workbook(BytesIO(b"".join(result.streaming_content)))
        cells = [str(c.value) for sheet in book for row in sheet.rows for c in row]
        self.assertIn("AI-" + str(failed.pk), cells)
        self.assertIn("Failed", cells)
        self.assertNotIn("AI-" + str(first.pk), cells)
        for text in (SECRET, ANSWER, "fixture-credential"):
            for output in (str(cells), str(report), str([e.changes for e in self.logs()])):
                self.assertNotIn(text, output)
        self.use(self.owner, self.remote)
        self.assertEqual(values(self.report())["requests"], "0")
        self.call("get", f"audit/{failed.pk}", status=404)
        for role in (Role.OPS, Role.FINANCE, Role.SALES, Role.VIEWER):
            self.use(self.member(role), self.workspace)
            self.call("get", "performance", dict(report="modeluse"), 400)
            self.call("get", "performance", params, 400)
            self.call("get", f"audit/{failed.pk}", status=403)
        self.assertEqual(self.model.call_count, 4)

    def test_newest_calls_stay_on_the_first_page_even_at_the_same_instant(self):
        self.ready()
        for _ in range(27):
            self.read()
        logs = list(self.logs())
        self.assertEqual(len(logs), 27)
        now = timezone.now()
        self.logs().update(created_at=now)
        self.logs().filter(pk=logs[0].pk).update(created_at=now + timedelta(seconds=1))
        expected = [f"/audit/{e.pk}" for e in [logs[0], *logs[:0:-1]]]
        self.assertEqual([row["href"] for row in self.report()["results"]], expected[:25])
        self.assertEqual([row["href"] for row in self.report(page=2)["results"]], expected[25:])

    def test_bilingual_report_queries_use_actual_results_without_an_extra_submission(self):
        self.ready()
        self.read()
        self.model.side_effect = ProviderError()
        self.read(502)
        for question, metric, value in [
            ("本月模型调用次数按调用目的", "requests", "2"),
            ("本月模型处理失败次数按模型版本", "failed", "1"),
            ("Failed model requests by response status", "failed", "1"),
            ("Model response validation rate", "response_rate", "50.00"),
            ("Model requests without a recorded result", "pending", "0"),
        ]:
            with self.subTest(question=question):
                result = self.ask(question)
                meta = questions.Reporting.checked(self, result, value)
                self.assertEqual((meta["report"], meta["metric"]), ("modeluse", metric))
        self.ask("Model requests without a recorded result excluding sales", status=400)
        self.assertEqual(self.model.call_count, 2)
        self.use(self.member(Role.OPS), self.workspace)
        self.ask("本月模型调用次数", status=403)
        self.assertEqual(self.model.call_count, 2)


@override_settings(OPENAI_API_KEY="fixture-credential", OPENAI_MODEL=MODEL)
class ReceiptCalls(AnnotatedMail):
    @patch("ops.assistant.model_response")
    def test_stale_receipt_has_a_request_but_never_a_post_or_a_reading(self, model):
        from ops.notices.models import CarrierNotice, ProofReading

        self.enable()
        j, r, _, doc, row = self.annotated()

        def change(*a, **kw):
            CarrierNotice.objects.filter(pk=doc["id"]).update(version=doc["version"] + 1)
            return {"items": [self.field()]}

        model.side_effect = change
        self.read_ai(doc, 409)
        entry = Audit.objects.get(action="model_request")
        self.assertEqual(
            (entry.changes["purpose"], entry.changes["scope"], entry.changes["row"]),
            ("receipt", "fragment", row["key"]),
        )
        self.assertEqual(
            (entry.changes["source"], entry.changes["source_id"], entry.changes["version"]),
            ("carriernotice", doc["id"], doc["version"]),
        )
        self.assertEqual(
            Audit.objects.get(action="model_result", target=entry.pk).changes["status"], "stale"
        )
        self.assertNotIn("Nina", str(entry.changes))
        self.assertFalse(ProofReading.objects.exists())
        self.actual(j, r, 0, "cleared")


@override_settings(OPENAI_API_KEY="fixture-credential", OPENAI_MODEL=MODEL)
class FieldSuggestions(BusinessCase):
    question = "查询空运出口单票，含包装的重量超过 327.85 kg，客户为“澜湾 X982”，按目的地分组"

    def setUp(self):
        super().setUp()
        network = patch(
            "ops.assistant.httpx.post", side_effect=AssertionError("Unexpected outbound request")
        )
        network.start()
        self.addCleanup(network.stop)
        flow = patch("ops.assistant.model_response")
        self.model = flow.start()
        self.addCleanup(flow.stop)
        self.model.return_value = {"field": "weight"}

    def enable(self):
        self.call("post", "team", dict(action="ai", active=True))

    def ask(self, status=200, *, mode="openai", text=None, fallback=False):
        return self.call(
            "post",
            "assist",
            dict(question=text or self.question, mode=mode, work=dict(fallback=fallback)),
            status,
        )

    def test_send_only_one_phrase_and_allowed_options_then_reask_locally(self):
        self.ask(403)
        self.enable()
        self.ask(400, mode="local")
        self.ask(400, text="查询单票，含保单号X982的重量超过 300 kg")
        self.model.assert_not_called()
        self.assertFalse(Audit.objects.filter(action="model_request").exists())
        self.use(self.member("ops"), self.workspace)
        with patch("ops.explore.service.Query.run") as execute:
            data = self.ask()
            execute.assert_not_called()
        self.assertEqual(data["mode"], "openai")
        self.assertNotIn("interaction", data)
        self.assertEqual(data["sources"], [])
        self.model.assert_called_once()
        args, kwargs = self.model.call_args
        self.assertEqual(set(args[1]), {"fields", "phrase"})
        self.assertEqual(args[1]["phrase"], "含包装的重量")
        self.assertIn("weight", args[1]["fields"])
        self.assertNotIn("actual_profit", args[1]["fields"])
        self.assertNotIn("margin_pct", str(kwargs))
        self.assertNotIn("澜湾", str(args))
        self.assertNotIn("327.85", str(args))
        corrected = data["suggestion"]["question"]
        self.assertEqual(corrected, self.question.replace("含包装的重量", "毛重"))
        view = self.ask(text=corrected, mode="local")["interaction"]["view"]
        self.assertEqual(view["group"], ["destination"])
        self.assertEqual(view["definition"]["where"]["all"][0]["value"], "327.85")
        self.model.assert_called_once()
        entry = Audit.objects.get(action="model_request")
        self.assertEqual((entry.changes["purpose"], entry.changes["scope"]), ("field", "fields"))
        for secret in ("含包装的重量", "澜湾", "327.85", "X982"):
            self.assertNotIn(secret, str(entry.changes))
        self.assertEqual(Audit.objects.get(action="model_result").changes["status"], "returned")

    def test_incompatible_choice_and_unavailable_provider_never_drop_a_condition(self):
        self.enable()
        for key in ("volume", "unknown"):
            self.model.return_value = {"field": key}
            response = self.ask()
            self.assertIsNone(response["suggestion"])
            self.assertNotIn("interaction", response)
        for bad in (
            {"field": "weight", "execute": "approved"},
            {"field": "private"},
            {"field": []},
            None,
        ):
            self.model.return_value = bad
            self.ask(502)
        self.model.side_effect = ProviderError()
        answer = self.ask(fallback=True)
        self.assertTrue(answer["degraded"])
        self.assertEqual(answer["mode"], "local")
        self.assertIsNone(answer["suggestion"])
        self.assertNotIn("interaction", answer)
        self.assertEqual(
            Audit.objects.filter(action="model_result", changes__status="failed").count(), 5
        )

    def test_field_match_in_flight_loses_its_grant(self):
        self.enable()
        user = self.member("ops")
        self.use(user, self.workspace)

        def revoke(*args, **kwargs):
            Membership.objects.filter(user=user).update(active=False)
            return {"field": "weight"}

        self.model.side_effect = revoke
        response = self.ask(403, fallback=True)
        self.assertNotIn("suggestion", response)
        self.assertEqual(Audit.objects.get(action="model_result").changes["status"], "restricted")

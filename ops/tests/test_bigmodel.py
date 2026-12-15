# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exercise the standard GLM contract through the HTTP application without external traffic."""

import base64
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from ops.dialogue.models import WorkTurn
from ops.models import Audit, Membership, Task

from .base import BusinessCase
from .test_scan import image

MODEL = "glm-5.3-flash"
URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
FICTITIOUS = "fixture-not-an-api-key"
SETTINGS = dict(
    AI_PROVIDER="bigmodel",
    GLM_API_KEY=FICTITIOUS,
    OPENAI_API_KEY="other-provider-fixture",
    OPENAI_MODEL="unrelated",
    AI_TRAINING_ONLY=True,
)
PRIVATE = "sensitive response fields must be discarded"


def result(text, *, model=MODEL, end="stop", **extra):
    return httpx.Response(
        200,
        json={
            "id": PRIVATE,
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "finish_reason": end,
                    "message": {
                        "role": "assistant",
                        "content": text,
                        "reasoning_content": PRIVATE,
                        **extra,
                    },
                }
            ],
            "usage": {
                "prompt_tokens": 32,
                "completion_tokens": 12,
                "prompt_tokens_details": {"cached_tokens": 3},
                "total_tokens": 44,
            },
        },
    )


class ProviderCase(BusinessCase):
    def setUp(self):
        super().setUp()
        self.workspace.training = True
        self.workspace.save(update_fields=["training"])
        self.approval = dict(action="ai", active=True, provider="bigmodel")
        self.question = dict(
            mode="bigmodel", question="工作概览", work=dict(scope="global", fallback=True)
        )
        model = patch("ops.assistant.httpx.post")
        self.http = model.start()
        self.addCleanup(model.stop)

    def enable(self):
        return self.call("post", "team", self.approval)["workspaces"][0]

    def answer(self, payload=None, **extra):
        return self.call("post", "assist", payload or self.question, **extra)


@override_settings(**SETTINGS)
class BigmodelAPI(ProviderCase):
    @override_settings(LOCAL_GLM=True, GLM_API_KEY="")
    def test_refresh_configure_rotate_revoke_and_live_scope_are_independent(self):
        from portfold import local_glm

        with (
            tempfile.TemporaryDirectory() as folder,
            patch(
                "portfold.local_glm.location", return_value=Path(folder) / "private" / "test.key"
            ),
        ):

            def state():
                return self.call("get", "session")["workspaces"]

            office = state()[0]
            self.assertTrue(office["ai_local_setup"])
            self.assertFalse(office["provider"])
            self.use(self.member("viewer"), self.workspace)
            self.assertFalse(state()[0]["ai_local_setup"])
            self.use(self.owner, self.workspace)
            local_glm.store("first.test-credential")
            first, real = state()
            self.assertTrue(first["provider"])
            self.assertFalse(first["ai"] or real["provider"])
            self.http.assert_not_called()
            self.enable()
            self.http.return_value = result("fixture")
            for credential in ("first.test-credential", "second.test-credential"):
                local_glm.store(credential)
                self.assertTrue(state()[0]["ai"])
                self.assertNotIn(credential, str(state()))
                self.answer()
                self.assertEqual(
                    self.http.call_args.kwargs["headers"]["Authorization"], "Bearer " + credential
                )
            path = local_glm.configured()
            path.chmod(0o644)
            self.answer(status=403)
            path.unlink()
            self.assertFalse(state()[0]["provider"])
            self.answer(status=403)
            self.assertEqual(self.http.call_count, 2)

    def test_existing_approval_other_office_old_client_and_read_only_cannot_send(self):
        self.workspace.ai_enabled = True
        self.workspace.save()
        session = self.call("get", "session")["workspaces"]
        self.assertNotIn(FICTITIOUS, str(session))
        self.assertTrue(session[0]["ai_reconfirm"])
        self.assertFalse(session[0]["ai"])
        self.assertFalse(session[1]["provider"])
        self.answer(status=403)
        self.call("post", "team", dict(action="ai", active=True), 403)
        self.use(self.owner, self.remote)
        self.call("post", "team", self.approval, 400)
        self.use(self.owner, self.workspace)
        self.assertTrue(self.enable()["ai"])
        self.answer(dict(self.question, mode="openai"), status=403)
        self.answer(HTTP_X_PORTFOLD_PROVIDER="openai", status=403)
        self.use(self.member("viewer"), self.workspace)
        self.answer(status=403)
        self.use(self.owner, self.workspace)
        with override_settings(AI_PROVIDER="openai", AI_TRAINING_ONLY=False):
            self.assertFalse(self.call("get", "session")["workspaces"][0]["ai"])
            self.answer(dict(self.question, mode="openai"), status=403)
        with override_settings(GLM_API_KEY=""):
            self.answer(status=403)
        self.http.assert_not_called()
        self.assertFalse(Audit.objects.filter(action="model_request").exists())

    def test_saved_browser_choice_cannot_outlive_the_grant_or_change_the_recipient(self):
        def current():
            return self.call("get", "session")["workspaces"][0]["chat_scope"]

        self.assertFalse(current())
        marker = self.enable()["chat_scope"]
        self.assertTrue(marker)
        self.assertEqual(current(), marker)
        original = dict(self.question, chat_scope=marker)
        self.use(self.member("ops"), self.workspace)
        self.assertNotEqual(current(), marker)
        self.answer(original, status=403)
        self.use(self.member("viewer"), self.workspace)
        self.assertFalse(current())
        self.use(self.owner, self.workspace)
        with override_settings(GLM_MODEL="future-version"):
            self.assertNotEqual(current(), marker)
            self.answer(original, status=403)
        self.call("post", "team", dict(action="ai", active=False))
        self.assertFalse(current())
        self.enable()
        self.assertNotEqual(current(), marker)
        self.answer(original, status=403)
        marker = current()
        Membership.objects.filter(workspace=self.workspace, user=self.owner).update(version=2)
        self.assertNotEqual(current(), marker)
        self.answer(dict(self.question, chat_scope=marker), status=403)
        self.http.assert_not_called()
        self.assertFalse(Audit.objects.filter(action="model_request").exists())

    def test_standard_request_receipt_metering_and_history_exclude_transport_data(self):
        office = self.enable()
        self.assertEqual((office["ai_provider"], office["model"]), ("bigmodel", MODEL))
        self.http.return_value = result("这是模拟响应。")
        key = str(uuid4())
        payload = dict(self.question, chat_scope=office["chat_scope"])
        data = self.answer(payload, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(data, self.answer(payload, HTTP_IDEMPOTENCY_KEY=key))
        self.http.assert_called_once()
        args, kw = self.http.call_args
        self.assertEqual(args, (URL,))
        self.assertFalse(kw["follow_redirects"] or kw["trust_env"])
        self.assertEqual(kw["headers"], {"Authorization": "Bearer " + FICTITIOUS})
        packet = kw["json"]
        self.assertEqual(packet["model"], MODEL)
        self.assertFalse(packet["stream"])
        self.assertNotIn("thinking", packet)
        self.assertNotIn("tools", packet)
        self.assertEqual([m["role"] for m in packet["messages"]], ["system", "user"])
        self.assertEqual(json.loads(packet["messages"][1]["content"])["question"], "工作概览")
        self.assertEqual((data["mode"], data["answer"]), ("bigmodel", "这是模拟响应。"))
        self.assertEqual(data["model_call"]["scope"], "overview")
        self.assertEqual(data["model_call"]["status"], "returned")
        self.assertEqual(WorkTurn.objects.get().reply["model_call"], data["model_call"])
        event = Audit.objects.get(action="model_request")
        self.assertEqual(data["model_call"]["id"], event.pk)
        self.assertNotIn(office["chat_scope"], str(packet))
        detail = self.call("get", f"audit/{event.pk}")["model_call"]
        self.assertEqual((detail["provider"], detail["served_model"]), ("bigmodel", MODEL))
        self.assertEqual((detail["usage"]["input"], detail["usage"]["cached"]), (32, 3))
        self.assertEqual(detail["usage"]["output"], 12)
        for hidden in (FICTITIOUS, PRIVATE, "other-provider-fixture"):
            self.assertNotIn(hidden, str([data, detail, list(Audit.objects.values("changes"))]))
        self.assertFalse(Task.objects.exists())

    def test_structured_instruction_needs_recipient_and_valid_original_evidence(self):
        self.enable()
        text = "空运出口\n毛重：100 kg"
        body = dict(use_model=True, text=text)
        self.call("post", "studio/read", body, 403)
        self.http.assert_not_called()
        opts = dict(HTTP_X_PORTFOLD_PROVIDER="bigmodel")
        item = dict(field="weight", value="100", certainty="explicit", quote="毛重：100 kg")
        self.http.return_value = result(json.dumps({"items": [item]}))
        observed = self.call("post", "studio/read", body, **opts)
        self.assertEqual(observed["fields"], {"weight": "100"})
        self.assertEqual(observed["provider"], MODEL)
        packet = self.http.call_args.kwargs["json"]
        self.assertEqual(packet["response_format"], {"type": "json_object"})
        self.assertIn("JSON Schema", packet["messages"][0]["content"])
        self.assertEqual(json.loads(packet["messages"][1]["content"]), {"source": text})
        for rejected in ('{"items":[],"execute":true}', '{"items":[],"items":[]}', "not JSON"):
            self.http.return_value = result(rejected)
            self.call("post", "studio/read", body, 502, **opts)
        self.assertEqual(Audit.objects.filter(action="brief_extract").count(), 1)

    def test_invalid_responses_have_distinct_local_fallback_and_no_automatic_retry(self):
        self.enable()
        cases = [
            (result("wrong", model="glm-5.3-flashx"), "wrong_model"),
            (result("partial", end="length"), "incomplete"),
            (result("guess", tool_calls=[{"name": "approve"}]), "invalid"),
            (result(""), "invalid"),
            (httpx.Response(200, text="invalid"), "invalid"),
            (httpx.Response(307, headers={"Location": "https://example.invalid"}), "unavailable"),
            (httpx.ConnectTimeout(PRIVATE), "timeout"),
        ]
        for status, code, failure in (
            (401, "1000", "authentication"),
            (403, "1220", "access"),
            (429, "1113", "balance"),
            (429, 1315, "key_type"),
            (429, 1302, "limit"),
            (400, 1301, "content"),
            (503, "1200", "unavailable"),
        ):
            body = {"error": {"code": code, "message": PRIVATE}}
            cases.append((httpx.Response(status, json=body), failure))
        self.http.side_effect = [response for response, _ in cases]
        for _, expected in cases:
            with self.subTest(expected=expected):
                reply = self.answer()
                self.assertEqual(reply["mode"], "local")
                self.assertTrue(reply["degraded"])
                self.assertEqual(reply["model_call"]["failure"], expected)
                self.assertNotIn(PRIVATE, str(reply))
        self.assertEqual(self.http.call_count, len(cases))
        events = Audit.objects.filter(action="model_result")
        self.assertEqual(events.filter(changes__status="failed").count(), len(cases))
        self.assertNotIn(PRIVATE, str(list(events.values_list("changes", flat=True))))
        self.assertFalse(Task.objects.exists())

    def test_grant_loss_during_dispatch_never_returns_a_result_or_a_fallback(self):
        self.enable()

        def revoke(*args, **kwargs):
            self.workspace.refresh_from_db()
            self.workspace.ai_provider = "openai"
            self.workspace.save(update_fields=["ai_provider"])
            return result("discard this response")

        self.http.side_effect = revoke
        self.answer(status=403)
        self.assertFalse(WorkTurn.objects.exists())
        self.assertEqual(Audit.objects.get(action="model_result").changes["status"], "restricted")

    def test_picture_submission_is_bounded_to_one_source_and_remains_a_proposal(self):
        self.enable()
        party = self.create("customers", dict(name="Training shipper"))
        job = self.create(
            "shipments",
            dict(
                origin="CNSHA",
                destination="USLAX",
                quantity=1,
                equipment="20GP",
                customer=party["id"],
            ),
        )
        sample = image()
        doc = self.create(
            "documents",
            dict(shipment=job["id"], kind="packing", file=SimpleUploadedFile("sample.png", sample)),
            format="multipart",
        )
        fields = dict(field="packages", value="12", quote="Packages: 12", certainty="explicit")
        self.http.return_value = result(json.dumps(dict(items=[fields])))
        suggestion = self.answer(dict(purpose="document", id=doc["id"], mode="bigmodel"))
        packet = self.http.call_args.kwargs["json"]
        text, picture = packet["messages"][1]["content"]
        self.assertEqual(text["type"], "text")
        self.assertEqual(picture["type"], "image_url")
        prefix, encoded = picture["image_url"]["url"].split(",", 1)
        self.assertEqual(prefix, "data:image/png;base64")
        self.assertEqual(base64.b64decode(encoded, validate=True), sample)
        self.assertNotIn(party["name"], str(packet))
        self.assertEqual(suggestion["checks"]["packages"]["status"], "image")
        self.assertEqual(self.call("get", f"documents/{doc['id']}")["fields"], doc["fields"])

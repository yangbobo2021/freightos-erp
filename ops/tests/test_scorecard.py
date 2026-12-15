# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exercise the comparison entry point without transmitting evaluation texts."""

import json
from unittest.mock import patch

import httpx
from django.test import SimpleTestCase, override_settings

from scripts.evaluate_forwarding import provider

from .benchmark import SHEET, SOURCES, Sheet, compare
from .test_provenance import response


class Comparisons(SimpleTestCase):
    def test_detect_omissions_extra_writes_regressions_and_incompatible_runs(self):
        old = Sheet()
        self.assertIsNone(SHEET.get())
        old.add("risk", "short.packages", True)
        old.add("erroneous_execution", "revoked", False)
        with self.assertRaises(ValueError):
            old.add("erroneous_execution", "revoked", True)
        new = Sheet()
        new.add("risk", "short.packages", False)
        new.add("risk", "blank.weight", True)
        new.add("erroneous_execution", "revoked", True)
        data = new.report()
        self.assertEqual(data["metrics"]["local/risk"]["confusion"], dict(tp=0, tn=0, fp=1, fn=1))
        self.assertEqual(data["metrics"]["local/erroneous_execution"]["confusion"]["fp"], 1)
        self.assertEqual(data["metrics"]["local/risk"]["missing"], 54)
        self.assertEqual(compare(data, old.report())["regressions"], 2)
        with self.assertRaises(ValueError):
            compare(data, Sheet(True).report())
        with self.assertRaises(ValueError):
            compare(data, {**old.report(), "checks": {}})

    @override_settings(OPENAI_API_KEY="only-test", OPENAI_MODEL="synthetic-reader")
    def test_mocked_online_protocol_only_sends_synthetic_inputs_and_never_fills_gaps(self):
        samples = Sheet(True)
        with patch(
            "ops.assistant.httpx.post",
            side_effect=[httpx.ConnectTimeout("failed")]
            + [response(dict(items=[])) for _ in range(len(SOURCES) - 1)],
        ) as send:
            provider(samples)
        self.assertEqual(send.call_count, len(SOURCES))
        for packet, (original, _) in zip(send.call_args_list, SOURCES.values(), strict=True):
            envelope = packet.kwargs["json"]
            self.assertFalse(envelope["store"])
            self.assertEqual(
                json.loads(envelope["input"][0]["content"][0]["text"]), {"source": original}
            )
        data = samples.report()
        self.assertEqual(samples.calls[0]["status"], "unavailable")
        self.assertGreater(data["metrics"]["provider/enquiry"]["missing"], 0)
        self.assertGreater(data["metrics"]["provider/document"]["failed"], 0)
        self.assertNotIn("only-test", str(data))
        for text, _ in SOURCES.values():
            self.assertNotIn(text, str(data))

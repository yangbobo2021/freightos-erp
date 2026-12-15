# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Check the release runner against mixed Django and browser catalogues."""

from unittest.mock import patch

from django.db import transaction
from django.test import SimpleTestCase
from django.test.utils import iter_test_cases

from portfold.verification import ProductRunner, forwarding_only
from scripts.check_suites import partition, trace

from .base import BusinessCase


class Profiles(SimpleTestCase):
    def test_unplanned_model_request_is_stopped_before_any_network_transport(self):
        from ops.assistant import model_response

        with (
            self.settings(OPENAI_API_KEY="isolated-test"),
            patch(
                "httpx.HTTPTransport.handle_request",
                side_effect=AssertionError("Reached transport"),
            ) as transport,
            self.assertRaisesMessage(
                AssertionError, "Unexpected external model request in the test suite."
            ),
        ):
            model_response("Describe a synthetic field", {"phrase": "Gross weight"})
        transport.assert_not_called()

    def test_mixed_fixture_splits_the_suite_without_duplicate_or_unmatched_cases(self):
        cases = [
            "ops.tests.test_product",
            "ops.tests.test_concurrency",
            "ops.tests.test_cartons",
            "ops.tests.test_variance",
            "ops.tests.test_tariff",
        ]

        def collect(key):
            runner = ProductRunner(product=key, verbosity=0, enable_faulthandler=False)
            suite = runner.build_suite(cases)
            return [test.id() for test in iter_test_cases(suite)]

        core, other = collect("base"), collect("operator")
        self.assertTrue(any("test_variance" in v for v in core))
        self.assertTrue(any("test_tariff" in v for v in other))
        self.assertFalse(any("test_tariff" in v for v in core))
        self.assertTrue(any("test_concurrency" in v for v in core))
        self.assertTrue(any("test_concurrency" in v for v in other))
        both = collect("all")
        self.assertEqual(set(core) | set(other), set(both))
        self.assertFalse(set(core) & set(other))
        for bad in [core[:-1], core + core[:1], core + other[:1]]:
            with self.assertRaises(ValueError):
                partition("fixture", both, bad, other)

    def test_extension_only_activity_cannot_certify_a_forwarding_requirement(self):
        core = {"web/tests/a.spec.ts::base"}
        other = {"ops/tests/test_road.py::Fleet.test_use"}
        goals = [{"id": k} for k in ("F001", "F002", "G001")]
        refs = [dict(id="F001", test=next(iter(core))), dict(id="F002", test=next(iter(other)))]
        self.assertEqual(trace(goals, refs, core, other), (["F002"], ["G001"]))
        with self.assertRaises(ValueError):
            trace(goals, refs + [dict(id="G001", test="unseen")], core, other)


class CoreGuard(BusinessCase):
    def test_base_runner_blocks_explicit_grants_and_retained_state(self):
        for key in ("extensions", "retained_extensions"):
            with (
                self.assertRaisesRegex(RuntimeError, "cannot grant"),
                transaction.atomic(),
                forwarding_only(),
            ):
                setattr(self.workspace, key, ["road"])
                self.workspace.save(update_fields=[key])
            self.workspace.refresh_from_db()
            self.assertFalse(getattr(self.workspace, key))

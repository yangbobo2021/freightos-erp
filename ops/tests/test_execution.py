# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Offline proof handling for the basic forwarding profile."""

import csv
import json
import tempfile
from io import StringIO
from pathlib import Path
from unittest import TestCase, TestSuite, TextTestRunner
from unittest.mock import patch

from django.test import SimpleTestCase

from scripts.run_evidence import Events, inspect, location, matrix, read_results, write_report


class EvidenceTests(SimpleTestCase):
    def setUp(self):
        self.run = "checks-40"
        self.rev = "0" * 40
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.here = Path(self.folder.name)
        self.backend = "ops/tests/test_fees.py::Fees.test_bill"
        self.browser = "web/tests/fees.spec.ts::Check payable"
        self.goals = [dict(id="G007", goal="Billing"), dict(id="G014", goal="Drill down")]
        self.refs = [
            dict(id="G007", test=self.backend),
            dict(id="G007", test=self.browser),
            dict(id="G014", test=self.backend),
            dict(id="G014", test="web/tests/operator.spec.ts::Extra"),
        ]
        self.cases = dict(sqlite={self.backend}, postgres={self.backend}, browser={self.browser})
        for surface, refs in self.cases.items():
            self.write(surface, [[key, "passed"] for key in refs])

    def write(self, engine, events, **kw):
        data = (
            dict(
                run=self.run,
                revision=self.rev,
                version=1,
                surface=engine,
                product="base",
                ok=True,
                tests=events,
            )
            | kw
        )
        (self.here / f"{engine}.json").write_text(json.dumps(data))
        return data

    def read(self):
        return read_results(self.here, self.run, self.rev, self.cases)

    def test_records_success_skip_and_failure_without_sensitive_logs(self):
        class Samples(TestCase):
            def test_work(self):
                pass

            def test_excluded(self):
                self.skipTest("private reason")

            def test_problem(self):
                self.fail("private trace")

        # Keep fixtures distinct from discovered application tests.
        Samples.__qualname__ = "Samples"
        suite = TestSuite(Samples("test_" + key) for key in ("work", "excluded", "problem"))
        result = TextTestRunner(stream=StringIO(), resultclass=Events).run(suite)
        with (
            patch("scripts.run_evidence.location", return_value=self.here),
            patch.dict("os.environ", PORTFOLD_CHECK_RUN=self.run, PORTFOLD_CHECK_REVISION=self.rev),
        ):
            result.save("postgresql")
        raw = (self.here / "postgres.json").read_text()
        self.assertNotIn("private", raw)
        events = json.loads(raw)
        self.assertFalse(events["ok"])
        self.assertEqual([e[1] for e in events["tests"]], ["passed", "skipped", "failed"])

    def test_missing_skipped_and_failed_scenarios_are_all_incomplete(self):
        (self.here / "postgres.json").unlink()
        self.write("sqlite", [[self.backend, "skipped"]])
        self.write("browser", [[self.browser, "failed"]], ok=False)
        data, issues = self.read()
        self.assertEqual(len(issues), 3)
        self.assertEqual(data["postgres"][self.backend], "missing")
        self.assertEqual(data["browser"][self.browser], "failed")
        self.assertEqual(data["sqlite"][self.backend], "skipped")
        self.write("postgres", [])
        data, issues = self.read()
        self.assertEqual(len(issues), 3)
        self.assertEqual(data["postgres"][self.backend], "missing")

        # An earlier pass must not mask a later omission, skip or failure.
        for engine, refs in self.cases.items():
            self.write(engine, [[name, "passed"] for name in refs])
        for engine, refs in self.cases.items():
            (first,) = refs
            extra = first + "_followup"
            refs.add(extra)
            for state in ("missing", "skipped", "failed", "passed"):
                rows = [[first, "passed"]]
                if state != "missing":
                    rows.append([extra, state])
                self.write(engine, rows)
                data, issues = self.read()
                self.assertEqual(data[engine], {first: "passed", extra: state})
                self.assertEqual(len(issues), int(state != "passed"))
                self.assertEqual(
                    any(err.startswith(engine + ":") for err in issues), state != "passed"
                )

    def test_old_or_repeated_results_cannot_complete_a_different_run(self):
        row = [self.backend, "passed"]
        for mod in (
            dict(run="other"),
            dict(revision="1" * 40),
            dict(surface="browser"),
            dict(product="operator"),
            dict(ok=1),
            dict(version=True),
            dict(log="private"),
        ):
            data = self.write("sqlite", [row], **mod)
            with self.assertRaises(ValueError):
                inspect(data, self.run, self.rev, "sqlite", {self.backend})
        for events in ([row, row], [[self.browser, "passed"]], [[self.backend, "unknown"]]):
            self.write("sqlite", events)
            self.assertTrue(self.read()[1])
        extra = self.backend + "_followup"
        self.cases["sqlite"].add(extra)
        next_row = [extra, "passed"]
        self.write("sqlite", [row, next_row])
        observed, issues = self.read()
        self.assertFalse(issues)
        self.assertEqual(observed["sqlite"], {self.backend: "passed", extra: "passed"})
        for events in (
            [row, next_row, row],
            [row, next_row, [self.browser, "passed"]],
            [row, [extra, "unknown"]],
        ):
            self.write("sqlite", events)
            rejected, issues = self.read()
            self.assertEqual(len(issues), 1)
            self.assertTrue(issues[0].startswith("sqlite:"))
            self.assertEqual(rejected["sqlite"], {self.backend: "missing", extra: "missing"})
        for run in ("", "..", "trial/other", "$tag"):
            with self.assertRaises(ValueError):
                location(run)

    def test_goal_counts_only_selected_base_tests_and_distinguishes_absent_surface(self):
        data, issues = self.read()
        self.assertFalse(issues)
        table = list(matrix(self.goals, self.refs, data))
        self.assertEqual(table[0][1], [(1, 1), (1, 1), (1, 1)])
        self.assertEqual(table[1][1], [(1, 1), (1, 1), (0, 0)])
        write_report(self.here, self.run, self.rev, self.goals, self.refs, data, issues)
        self.assertFalse(issues)
        report = (self.here / "summary.md").read_text()
        self.assertCountEqual(
            [r for r in report.splitlines() if r.startswith("| G")],
            [
                "| G007 | Billing | 1/1 | 1/1 | 1/1 |",
                "| G014 | Drill down | 1/1 | 1/1 | — |",
            ],
        )
        self.assertIn(self.rev, report)
        with (self.here / "scenarios.csv").open(newline="", encoding="utf-8") as source:
            header, *rows = csv.reader(source)
        self.assertEqual(header, ["revision", "run", "surface", "status", "goals", "test"])
        self.assertCountEqual(
            rows,
            [
                [self.rev, self.run, "sqlite", "passed", "G007 G014", self.backend],
                [self.rev, self.run, "postgres", "passed", "G007 G014", self.backend],
                [self.rev, self.run, "browser", "passed", "G007", self.browser],
            ],
        )
        self.write("postgres", [[self.backend, "failed"]])
        self.write("browser", [[self.browser, "skipped"]])
        data, issues = self.read()
        self.assertEqual(len(issues), 2)
        write_report(self.here, self.run, self.rev, self.goals, self.refs, data, issues)
        partial = (self.here / "summary.md").read_text()
        self.assertCountEqual(
            [r for r in partial.splitlines() if r.startswith("| G")],
            [
                "| G007 | Billing | 1/1 | 0/1 | 0/1 |",
                "| G014 | Drill down | 1/1 | 0/1 | — |",
            ],
        )
        with (self.here / "scenarios.csv").open(newline="", encoding="utf-8") as source:
            header, *rows = csv.reader(source)
        self.assertCountEqual(
            rows,
            [
                [self.rev, self.run, "sqlite", "passed", "G007 G014", self.backend],
                [self.rev, self.run, "postgres", "failed", "G007 G014", self.backend],
                [self.rev, self.run, "browser", "skipped", "G007", self.browser],
            ],
        )
        extra = "ops/tests/test_fees.py::Fees.test_correction"
        generic = "ops/tests/test_base.py::Common.test_language"
        ui = "web/tests/fees.spec.ts::Correct a bill"
        shared = "web/tests/common.spec.ts::Choose locale"
        self.refs += [dict(id="G007", test=extra), dict(id="G007", test=ui)]
        for engine in ("sqlite", "postgres"):
            self.cases[engine].update({extra, generic})
            self.write(engine, [[self.backend, "passed"], [extra, "failed"], [generic, "passed"]])
        self.cases["browser"].update({ui, shared})
        self.write("browser", [[self.browser, "passed"], [ui, "skipped"]])
        data, issues = self.read()
        self.assertEqual(len(issues), 3)
        grouped = list(matrix(self.goals, self.refs, data))
        self.assertEqual(grouped[0][1], [(1, 2), (1, 2), (1, 2)])
        self.assertEqual(grouped[1][1], [(1, 1), (1, 1), (0, 0)])
        write_report(self.here, self.run, self.rev, self.goals, self.refs, data, issues)
        combined = (self.here / "summary.md").read_text()
        self.assertCountEqual(
            [r for r in combined.splitlines() if r.startswith("| G")],
            [
                "| G007 | Billing | 1/2 | 1/2 | 1/2 |",
                "| G014 | Drill down | 1/1 | 1/1 | — |",
            ],
        )
        for name in ("SQLite", "PostgreSQL"):
            self.assertIn(f"| {name} | 2 | 1 | 0 | 0 |", combined)
        self.assertIn("| Playwright | 1 | 0 | 1 | 1 |", combined)
        with (self.here / "scenarios.csv").open(newline="", encoding="utf-8") as source:
            _, *rows = csv.reader(source)
        expected = []
        for engine in ("sqlite", "postgres"):
            expected.extend(
                [
                    [self.rev, self.run, engine, "passed", "G007 G014", self.backend],
                    [self.rev, self.run, engine, "failed", "G007", extra],
                    [self.rev, self.run, engine, "passed", "", generic],
                ]
            )
        expected.extend(
            [
                [self.rev, self.run, "browser", "passed", "G007", self.browser],
                [self.rev, self.run, "browser", "skipped", "G007", ui],
                [self.rev, self.run, "browser", "missing", "", shared],
            ]
        )
        self.assertCountEqual(rows, expected)
        issues = []
        write_report(self.here, self.run, self.rev, self.goals, self.refs[:1], data, issues)
        self.assertTrue(issues)

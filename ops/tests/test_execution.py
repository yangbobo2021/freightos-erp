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
        self.goals = [
            dict(id="G007", goal="Billing", track="billing"),
            dict(id="G014", goal="Drill down", track="analytics"),
        ]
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
            # Read the written file with the independently selected release and run.
            rejected, issues = self.read()
            self.assertEqual(issues, ["sqlite: missing or invalid result file"], mod)
            self.assertEqual(
                rejected,
                {
                    "sqlite": {self.backend: "missing"},
                    "postgres": {self.backend: "passed"},
                    "browser": {self.browser: "passed"},
                },
                mod,
            )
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

    def test_each_track_exposes_its_own_gaps_and_pins_how_to_reproduce_both_runs(self):
        self.goals += [
            dict(id="F002", goal="Arrival", track="forwarding"),
            dict(id="I010", goal="Plan", track="intelligence"),
            dict(id="G012", goal="Collect", track="billing"),
            dict(id="I011", goal="Recheck", track="intelligence"),
            dict(id="I012", goal="Review", track="intelligence"),
        ]
        extra = self.backend + "_second"
        ui = self.browser + " approval"
        self.refs += [
            dict(id="F002", test=ui),
            dict(id="I010", test=self.backend),
            dict(id="G012", test=extra),
            dict(id="I011", test=ui),
            dict(id="I012", test=ui),
            dict(id="I012", test=extra),
        ]
        self.cases["sqlite"].add(extra)
        self.cases["postgres"].add(extra)
        self.cases["browser"].add(ui)

        for index, (rev, run) in enumerate((("2" * 40, "trial-A"), ("3" * 40, "trial-B"))):
            self.rev, self.run = rev, run
            self.write("sqlite", [[self.backend, "passed"], [extra, "passed"]])
            self.write(
                "postgres", [[self.backend, "passed"], [extra, "failed" if index else "passed"]]
            )
            self.write(
                "browser", [[self.browser, "passed"], [ui, "skipped" if index else "passed"]]
            )
            data, issues = self.read()
            self.assertEqual(len(issues), index * 2)
            write_report(self.here, run, rev, self.goals, self.refs, data, issues)
            summary = (self.here / "summary.md").read_text()
            self.assertIn(f"提交 `{rev}` · 运行 `{run}`", summary)
            observed, _, after = summary.partition("## 待接通与独立核实")
            pending, _, replay = after.partition("## 复现步骤")
            self.assertIn("## 实测结果", observed)
            self.assertEqual(
                [
                    line
                    for line in observed.splitlines()
                    if line.startswith(
                        ("| 货代履约 ", "| 账单与结算 ", "| 运营分析 ", "| 智能作业 ")
                    )
                ],
                [
                    f"| 货代履约 | 1 | {1 - index} | {index} | 0 |",
                    f"| 账单与结算 | 2 | {2 - index} | {index} | 1 |",
                    "| 运营分析 | 1 | 1 | 0 | 1 |",
                    f"| 智能作业 | 3 | {3 - index * 2} | {index * 2} | 1 |",
                ],
            )
            self.assertIn(f"| PostgreSQL | {2 - index} | {index} | 0 | 0 |", observed)
            self.assertIn(f"| Playwright | {2 - index} | 0 | {index} | 0 |", observed)
            self.assertIn("scenarios.csv", observed)
            base = "https://github.com/yangbobo2021/freightos-erp/blob/" + rev + "/"
            self.assertEqual(
                [s for s in pending.splitlines() if s.strip() and not s.startswith("#")],
                [
                    f"- [智能作业]({base}docs/intelligence.md)中的外部模型调用使用模拟响应。启用真实模型前须确认处理范围、授权与实测质量。",
                    f"- 承运人、海关、银行等真实连接和各地资格须由对应机构核实。查看[对标范围与独立验收条件]({base}docs/benchmark.md)。",
                    f"- 生产环境须另行验证[部署与切换]({base}docs/deployment.md)，并在隔离环境使用受控备份进行[恢复演练]({base}docs/recovery.md)。",
                ],
            )
            for section, paths in (
                (
                    pending,
                    [
                        "docs/benchmark.md",
                        "docs/recovery.md",
                        "docs/deployment.md",
                        "docs/intelligence.md",
                    ],
                ),
                (replay, ["docs/verification.md", ".github/workflows/ci.yml"]),
            ):
                for path in paths:
                    self.assertIn(f"]({base}{path})", section)
                    self.assertTrue((Path(__file__).resolve().parents[2] / path).is_file())
            self.assertIn(f"git checkout --detach {rev}", replay)
            self.assertIn("uv sync --frozen", replay)
            self.assertIn("npm --prefix web ci", replay)
            steps = replay.split("```sh\n", 1)[1].split("```", 1)[0].splitlines()
            export = "export PORTFOLD_CHECK_RUN=recheck-$(.venv/bin/python -m uuid)"
            self.assertEqual([s for s in steps if "PORTFOLD_CHECK_RUN=" in s], [export])
            start = steps.index(export)
            self.assertEqual(
                steps[start:],
                [
                    export,
                    "PORTFOLD_BROWSER=chrome ./scripts/verify.sh --postgres base",
                    '.venv/bin/python scripts/check_suites.py --complete --observed "$PORTFOLD_CHECK_RUN"',
                    'echo "$workdir/portfold/.local/checks/$PORTFOLD_CHECK_RUN/"',
                    ")",
                ],
            )
            self.assertNotIn(run, replay)
            self.assertNotIn("PORTFOLD_OPENAI_API_KEY", summary)

    def test_native_items_require_both_engines_and_all_four_journeys(self):
        from scripts.native_evidence import CASES, INTENT, bindings
        from scripts.reference_scope import read_csv

        tests = {row["test"] for row in read_csv(CASES)}
        backend = {row for row in tests if row.startswith("ops/tests/")}
        browser = {row for row in tests if row.startswith("web/tests/")}
        native = bindings(backend, browser)
        self.assertEqual(len(native[0]), 14)
        lines = CASES.read_text().splitlines()
        copy = self.here / "cases.csv"
        for fragment in (
            "::A lead publishes",
            "test_air_export",
            "::air import follows",
            "test_ocean_import",
            "::ocean export follows",
        ):
            with self.subTest(fragment=fragment):
                copy.write_text("\n".join(line for line in lines if fragment not in line))
                with self.assertRaisesRegex(ValueError, "missing surface|missing journey"):
                    bindings(backend, browser, cases=copy)
        copy.write_text("\n".join([*lines, lines[-1]]))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            bindings(backend, browser, cases=copy)
        copy.write_text(INTENT.read_text().replace(" 09 P2 ", " 08 P2 "))
        with self.assertRaisesRegex(ValueError, "checklist"):
            bindings(backend, browser, intent=copy)
        with self.assertRaisesRegex(ValueError, "missing basic scenario"):
            bindings(backend, set())

        # Replay isolated fixture events through the same report generator.
        self.cases = dict(sqlite=backend, postgres=backend, browser=browser)
        for surface, names in self.cases.items():
            self.write(surface, [[key, "passed"] for key in names])
        air = next(test for test in backend if test.endswith(".test_air_import"))
        goals = [dict(id="F001", goal="File", track="forwarding")]
        refs = [dict(id="F001", test=air)]
        for state in ("passed", "skipped"):
            self.write("postgres", [[ref, state if ref == air else "passed"] for ref in backend])
            data, issues = self.read()
            write_report(self.here, self.run, self.rev, goals, refs, data, issues, native)
            self.assertEqual(bool(issues), state != "passed")
            report = (self.here / "summary.md").read_text()
            self.assertIn("现有引用均成功 " + ("14" if state == "passed" else "13") + " 项", report)
            self.assertEqual(sum(s.startswith("| N") for s in report.splitlines()), 14)
            rows = read_csv(self.here / "scenarios.csv")
            self.assertEqual(len(rows), len(backend) * 2 + len(browser))
            pair = [row for row in rows if row["test"] == air]
            self.assertEqual([row["goals"] for row in pair], ["F001 N14"] * 2)
            self.assertEqual([row["status"] for row in pair], ["passed", state])

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Check the inventory, absent scenarios and the distinction between evidence and sign-off."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from django.test import SimpleTestCase

from ops.metrics.views import REPORTS
from scripts.measure_catalog import TARGET, check, render, sizes, validate
from scripts.reference_scope import (
    BASE,
    check_inventory,
    differences,
    parse,
    read_csv,
    release_checks,
    selected,
)


class ScopeTests(SimpleTestCase):
    def setUp(self):
        self.rows, self.goals, self.evidence = [
            read_csv(BASE / file) for file in ("sources.csv", "outcomes.csv", "evidence.csv")
        ]

    def test_verify_inputs_and_detect_drift(self):
        sample = '<table class="cvp-table"><tr><td><span class="badge">Promo</span><sup class="info-icon" title="Tips">i</sup> Origin &amp; route<sup>2</sup></td><td><img alt="Yes"></td><td>No</td></tr></table>'
        self.assertEqual(parse(sample), [(1, "Origin & route", "Tips", "Yes No")])
        self.assertFalse(differences(self.rows, self.rows))
        self.assertTrue(differences(self.rows, self.rows[1:]))
        changed = [dict(s) for s in self.rows]
        changed[1]["content"] = "e" * 64
        self.assertIn("F002", " ".join(differences(self.rows, changed)))
        self.assertTrue(differences(self.rows, [self.rows[1], self.rows[0], *self.rows[2:]]))
        check_inventory(self.rows, self.goals, self.evidence)
        with self.assertRaises(ValueError):
            check_inventory(self.rows, self.goals[:-1], self.evidence)
        with self.assertRaises(ValueError):
            check_inventory(
                self.rows, self.goals, [{"id": "A001", "test": __file__ + "::Missing.test_case"}]
            )

    def test_forwarder_evidence_is_distinct_from_hazardous_warehouse_operations(self):
        core = {v["id"] for v in selected(self.goals, "base")}
        self.assertTrue({"G026", "F014", "F015", "F050"} <= core)
        self.assertNotIn("F036", core)
        for key, target in (("F036", "forwarding"), ("F015", "extension"), ("G026", "external")):
            with self.assertRaisesRegex(ValueError, "scope"):
                check_inventory(
                    self.rows,
                    [dict(row, track=target) if row["id"] == key else row for row in self.goals],
                    self.evidence,
                )

        def proofs(key):
            return {r["test"] for r in self.evidence if r["id"] == key}

        self.assertTrue(proofs("G026"))
        self.assertFalse(proofs("G026") & proofs("F036"))

    def test_release_checks_require_current_evidence(self):
        old = [
            {
                "id": "A001",
                "outcome": "verified",
                "reviewer": "QA",
                "revision": "yesterday",
                "evidence": "receipt",
            }
        ]
        rows = [{"id": "A001", "type": "business"}, {"id": "A002", "type": "network"}]
        self.assertEqual(len(list(release_checks(rows, [], old, "today"))), 3)
        self.assertEqual(len(list(release_checks(rows, [{"id": "A001"}], old, "yesterday"))), 1)

    def test_forwarder_scope_cannot_drop_air_billing_insights_or_decisions(self):
        rows = selected(self.goals, "base")
        core = {v["id"] for v in rows}
        self.assertTrue({"A001", "G007", "G014", "N012", "G020"} <= core)
        self.assertFalse({"E001", "Y001", "F099", "F220", "A017"} & core)
        for ident, invalid in (
            ("G007", "extension"),
            ("A003", "external"),
            ("N016", "extension"),
            ("G012", ""),
            ("F099", "unknown"),
        ):
            changed = [
                dict(row, track=invalid) if row["id"] == ident else row for row in self.goals
            ]
            with self.assertRaisesRegex(ValueError, "scope " + ident):
                check_inventory(self.rows, changed, self.evidence)
        self.assertEqual(
            len(rows)
            + len(selected(self.goals, "extension"))
            + len(selected(self.goals, "external")),
            len(self.goals),
        )
        all_checks = list(release_checks(self.goals, self.evidence, [], "rev"))
        base_checks = list(release_checks(rows, self.evidence, [], "rev"))
        self.assertTrue(any(c.startswith("Y001") for c in all_checks))
        self.assertFalse(any(c.startswith("Y001") for c in base_checks))
        self.assertTrue(any(c.startswith("G014") for c in base_checks))


class MeasureCatalog(SimpleTestCase):
    def test_reader_document_cannot_drift_from_live_report_choices(self):
        catalog = render()
        self.assertEqual(catalog, TARGET.read_text(encoding="utf-8"))
        count, measures, rotations = sizes(REPORTS)
        self.assertIn(f"共 {count} 张报表、{measures} 个指标", catalog)
        self.assertIn(f"{rotations} 次选取", catalog)
        self.assertIn(f"{2 * measures} 个中英文全称", catalog)
        for report in REPORTS:
            self.assertEqual(catalog.count("\n## " + report.key + "\n"), 1)
        with TemporaryDirectory() as temp:
            copy = Path(temp) / "catalog.md"
            copy.write_text(catalog + "old")
            with self.assertRaisesRegex(ValueError, "write-catalog"):
                check(target=copy)
            self.assertEqual(copy.read_text(), catalog + "old")
            check(target=copy, write=True)
            self.assertEqual(copy.read_text(), catalog)

    def test_invalid_defaults_ambiguous_titles_and_sentences_as_units_fail_the_check(self):
        first, second = REPORTS[:2]
        a, b = first.measures[:2]
        for bad in (
            replace(first, key=second.key),
            replace(first, title="Volume"),
            replace(first, title="重复|" + second.title.split("|")[1]),
            replace(first, metric="unknown"),
            replace(first, group="unknown"),
            replace(first, roles=("nobody",)),
            replace(first, measures=(a, a)),
            replace(first, measures=(a, replace(b, title=a.title))),
            replace(
                first, measures=(replace(a, unit="Only count completed jobs.|仅限完成的业务。"),)
            ),
            replace(first, measures=(replace(a, mode="rate", unit=""),)),
            replace(first, measures=(replace(a, mode="ratio", unit="%", base=""),)),
        ):
            with self.subTest(report=bad.key), self.assertRaises(ValueError):
                validate([bad, second])

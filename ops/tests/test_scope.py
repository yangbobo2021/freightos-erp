# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Check the inventory, absent scenarios and the distinction between evidence and sign-off."""

from django.test import SimpleTestCase

from scripts.reference_scope import (
    BASE,
    check_inventory,
    differences,
    parse,
    read_csv,
    release_checks,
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
        rows = [{"id": "A001", "type": "core"}, {"id": "A002", "type": "network"}]
        self.assertEqual(len(list(release_checks(rows, [], old, "today"))), 3)
        self.assertEqual(len(list(release_checks(rows, [{"id": "A001"}], old, "yesterday"))), 1)

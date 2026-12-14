# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Check the inventory, absent scenarios and the distinction between evidence and sign-off."""

from collections import Counter
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from django.test import SimpleTestCase

from ops.metrics.views import REPORTS
from scripts.measure_catalog import TARGET, check, render, sizes, validate
from scripts.reference_scope import (
    BASE,
    check_decisions,
    check_inventory,
    delivery_rules,
    differences,
    parse,
    read_csv,
    release_checks,
    selected,
)
from scripts.reference_scope import report as scope_report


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

    def test_classify_all_business_goals_independently_of_specialist_boards(self):
        groups = read_csv(BASE / "rules.csv")
        rules = delivery_rules(groups)
        check_decisions(self.goals, rules)
        self.assertCountEqual(rules, [r["id"] for r in self.goals])
        expected = {
            "forwarding": 84,
            "billing": 19,
            "analytics": 13,
            "intelligence": 32,
            "external": 73,
            "extension": 201,
        }
        self.assertEqual(Counter(r["track"] for r in self.goals), expected)
        for tag, n in expected.items():
            items = selected(self.goals, tag)
            self.assertEqual(len(items), n)
            self.assertCountEqual(
                [v["id"] for v in items], [k for k, v in rules.items() if v["track"] == tag]
            )
        all_basic = [v["id"] for v in selected(self.goals, "base")]
        expected_basic = [
            k
            for k, v in rules.items()
            if v["track"] in ("forwarding", "billing", "analytics", "intelligence")
        ]
        self.assertCountEqual(all_basic, expected_basic)
        basic = set(all_basic)
        self.assertEqual(len(basic), 148)
        for tag, keys in [
            ("forwarding", "A001 A014 F001 F002 F005 F014 F015 F050 G001 G020 G026 K004"),
            ("billing", "F006 F102 F106 G007 G009 G011 G021 G023 G024"),
            ("analytics", "F020 F128 F149 F150 G012 G013 G014 G015 G025"),
            ("intelligence", "N001 N012 N016 N018 F113 G016 G017 G018 G019"),
            ("extension", "F036 F099 K003 Y001 R001 E001 T001 V001 W001 B001"),
            ("external", "A015 A016 A017 F051 F108 F140 N013"),
        ]:
            for k in keys.split():
                self.assertEqual(rules[k]["track"], tag, k)
                self.assertEqual(k in basic, tag not in ("extension", "external"), k)
        self.assertEqual(
            [rules[k]["type"] for k in ["A001", "A015", "A016", "F140", "F005", "F106"]],
            ["business", "network", "regional", "assurance", "network", "regional"],
        )
        manual = (BASE.parent / "capabilities.md").read_text(encoding="utf-8")
        self.assertEqual(scope_report(self.goals, self.rows, self.evidence), manual)
        for group in groups:
            self.assertTrue(group["reason"].strip())
            self.assertIn("| " + group["ids"] + " | " + group["reason"] + " |", manual)
        for row in self.goals:
            self.assertTrue(row["role"].strip() and row["goal"].strip())
            self.assertEqual(
                (row["track"], row["type"]), (rules[row["id"]]["track"], rules[row["id"]]["type"])
            )
            self.assertEqual(manual.count("\n| " + row["id"] + " | "), 1)

    def test_unapproved_scope_changes_and_incomplete_justifications_are_identified(self):
        groups = read_csv(BASE / "rules.csv")
        rules = delivery_rules(groups)
        for i, item in enumerate(self.goals):
            key = item["id"]
            self.assertIn(key, rules)
            for field, target in [
                (
                    "track",
                    "forwarding" if item["track"] in ("extension", "external") else "extension",
                ),
                ("type", "assurance" if item["type"] == "business" else "business"),
            ]:
                wrong = dict(item, **{field: target})
                with self.assertRaisesRegex(ValueError, rf"scope {key}$"):
                    check_decisions([*self.goals[:i], wrong, *self.goals[i + 1 :]], rules)
            with self.assertRaisesRegex(ValueError, rf"scope {key}$"):
                check_decisions(self.goals, {x: y for x, y in rules.items() if x != key})
            with self.assertRaisesRegex(ValueError, rf"scope decisions {key}$"):
                check_decisions([*self.goals[:i], *self.goals[i + 1 :]], rules)
            with self.assertRaisesRegex(ValueError, rf"Duplicate scope decision for {key}$"):
                delivery_rules([*groups, dict(rules[key], ids=key)])
        for group in groups:
            with self.assertRaisesRegex(ValueError, "Missing scope decision"):
                delivery_rules([dict(group, reason=" ")])
        for invalid in ("F003-002", "A001-B003", "G000", "G002-0", "n018", "A1234", ""):
            with self.assertRaises(ValueError):
                delivery_rules([dict(groups[0], ids=invalid)])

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

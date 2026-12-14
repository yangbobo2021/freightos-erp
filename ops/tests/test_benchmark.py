# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Review the independent crosswalk without storing a supplier page in the repository."""

import hashlib
import io
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import SimpleTestCase

from scripts import reference_scope as scope
from scripts import run_evidence

# Reviewed 2026-12-12. Re-check each changed source and its mapped outcomes before repinning.
INDEX = {
    "forward": (229, 26, "de05ef5c27eeb75ce77d7a9031e7b5ed9a6a906f97778864e69c9efc581fafe6"),
    "customs": (199, 23, "f52c66e1bb357ac9889613a1b0117973a3b366248c81dcce5bb71919bdf4cd08"),
    "warehouse": (195, 22, "b26551f7608b42327a96dc5db9a61e0a2f860423d0c34ac75ab4af08f4f3bb74"),
    "land": (198, 23, "088177737c83e2ebffbfd9e3b2bd90d01d79f0b62e44ebc9bb33db9300986690"),
}


class Crosswalk(SimpleTestCase):
    def setUp(self):
        self.rows, self.targets, self.evidence = [
            scope.read_csv(scope.BASE / name)
            for name in ("sources.csv", "outcomes.csv", "evidence.csv")
        ]

    def test_every_public_position_retains_the_reviewed_fingerprint_and_business_mapping(self):
        scope.check_inventory(self.rows, self.targets, self.evidence)
        self.assertEqual(set(scope.SOURCES), set(INDEX))
        self.assertEqual(len(self.rows), 821)
        self.assertEqual(len({r["label"] for r in self.rows}), 242)
        assigned = {r["id"] for r in self.rows}
        self.assertEqual(assigned, {f"F{i:03d}" for i in range(1, 234)})
        for key, (count, groups, expected) in INDEX.items():
            raw = [x for x in self.rows if x["source"] == key]
            self.assertEqual([int(r["row"]) for r in raw], list(range(1, count + 1)))
            self.assertEqual({int(r["table"]) for r in raw}, set(range(1, groups + 1)))
            lines = [
                "/".join(x[k] for k in ("row", "table", "label", "content", "id")) for x in raw
            ]
            self.assertEqual(
                hashlib.sha256("\n".join(lines).encode("ascii")).hexdigest(), expected, key
            )
        self.assertEqual(len(self.targets), 422)
        self.assertEqual(len({t["id"] for t in self.targets} - assigned), 189)
        self.assertEqual(scope.differences(self.rows, list(self.rows)), [])

    def test_air_and_generic_obligations_have_test_references_without_claiming_network_access(self):
        base = scope.selected(self.targets, "base")
        self.assertEqual(
            Counter(x["track"] for x in base),
            {"forwarding": 84, "billing": 19, "analytics": 13, "intelligence": 32},
        )
        # Expand the scope ledger independently of the code selecting and grouping goals.
        tracks = {"forwarding", "billing", "analytics", "intelligence"}
        expected = []
        for rule in scope.read_csv(scope.BASE / "rules.csv"):
            if rule["track"] not in tracks:
                continue
            for span in rule["ids"].split():
                start, _, end = span[1:].partition("-")
                for n in range(int(start), int(end or start) + 1):
                    expected.append((f"{span[0]}{n:03}", rule["track"], rule["type"]))
        self.assertEqual(len({key for key, _, _ in expected}), 148)
        self.assertEqual(len(expected), 148)
        self.assertCountEqual([(r["id"], r["track"], r["type"]) for r in base], expected)
        core = {r["id"] for r in base}
        self.assertEqual(core & {r["id"] for r in self.evidence}, core)
        self.assertTrue({f"G{i:03d}" for i in range(1, 27)} <= core)
        self.assertTrue({f"N{i:03d}" for i in range(1, 19) if i != 13} <= core)
        air = {f"A{i:03d}" for i in range(1, 15)}
        self.assertEqual({k for k in core if k.startswith("A")}, air)
        for key in air | {"G007", "G014", "G018"}:
            refs = {r["test"].split("/")[0] for r in self.evidence if r["id"] == key}
            self.assertEqual(refs, {"ops", "web"}, key)
        network = {"A015": "network", "A016": "regional", "A017": "network", "N013": "network"}
        external = {
            r["id"]: r["type"]
            for r in scope.selected(self.targets, "external")
            if r["id"] in network
        }
        self.assertEqual(external, network)
        self.assertFalse(core & network.keys())
        self.assertIn("N013", {r["id"] for r in self.evidence})
        checks = set(scope.release_checks(self.targets, self.evidence, [], "review-commit"))
        self.assertTrue(
            {key + " pending " + kind + " verification" for key, kind in network.items()} <= checks
        )
        first = set(scope.release_checks(base, self.evidence, [], "review-commit"))
        self.assertEqual(first, {r["id"] + " pending " + r["type"] + " verification" for r in base})

    def test_source_comparison_locates_addition_removal_reordering_and_changed_audience(self):
        with (
            TemporaryDirectory() as root,
            patch.object(scope, "urlopen", side_effect=AssertionError),
        ):
            # Independent fixtures use the same public page structure but original sample text.
            def page(key, mark):
                return "".join(
                    f'<table class="cvp-table"><tr><td><sup class="info-icon" title="Fee {i}"></sup>{key} &amp; tax {i}</td>'
                    f'<td><img alt="Yes"></td><td>{mark if i == 2 else "No"}</td></tr></table>'
                    for i in (1, 2)
                )

            for key in INDEX:
                Path(root, key + ".html").write_text(page(key, "No"))
            records = list(scope.fetch(Path(root)))
            Path(root, "land.html").write_text(page("land", "Yes"))
            updated = [r for r, _, _ in scope.fetch(Path(root))]
        original = []
        for k, source in enumerate(INDEX):
            for i in (1, 2):
                name = f"{source} & tax {i}"
                record = dict(
                    source=source,
                    table=str(i),
                    row=str(i),
                    label=hashlib.sha256(name.encode()).hexdigest(),
                    content=hashlib.sha256(f"{name}|fee {i}|yes no".encode()).hexdigest(),
                )
                self.assertEqual(records[2 * k + i - 1], (record, name, f"Fee {i}"))
                original.append(dict(record, id=f"F{2 * k + i:03}"))
        self.assertEqual(len(records), 8)
        new_digest = hashlib.sha256(b"land & tax 2|fee 2|yes yes").hexdigest()
        self.assertEqual(
            updated, [*[r for r, _, _ in records[:-1]], dict(records[-1][0], content=new_digest)]
        )
        self.assertEqual(
            scope.differences(original, updated),
            [
                "land: +1 / -1, order/content changed",
                "  land row 2 is the first differing position",
                f"  land row 2, fingerprint {new_digest[:12]} needs review",
                "  previous land row 2 (F008) no exact match",
            ],
        )
        new = dict(self.rows[0], label="a" * 64, content="d" * 64)
        changes = scope.differences(self.rows, [new, *self.rows])
        self.assertIn("forward: +1 / -0, order/content changed", changes)
        self.assertTrue(any("row 1, fingerprint dddddddddddd needs review" in s for s in changes))
        deleted = scope.differences(self.rows, self.rows[1:])
        self.assertTrue(any("previous forward row 1 (F001) no exact match" in s for s in deleted))
        changed = scope.differences(
            self.rows, [dict(self.rows[0], content="e" * 64), *self.rows[1:]]
        )
        self.assertIn("forward: +1 / -1, order/content changed", changed)
        reordered = scope.differences(self.rows, [self.rows[1], self.rows[0], *self.rows[2:]])
        self.assertIn("  forward row 1 is the first differing position", reordered)
        self.assertEqual(
            scope.differences(self.rows, [*self.rows, dict(new, source="another")]),
            ["another: unregistered source"],
        )

    def test_unknown_source_bad_table_and_broken_scenario_references_are_not_accepted(self):
        for edit, error in [
            ({"id": "F999"}, "Unmapped source"),
            ({"table": "0"}, "Broken source index"),
            ({"table": "2"}, "Broken source index"),
            ({"source": "new"}, "Unexpected source inventory"),
        ]:
            rows = [dict(self.rows[0], **edit), *self.rows[1:]]
            with self.assertRaisesRegex(ValueError, error):
                scope.check_inventory(rows, self.targets, [])
        for key in INDEX:
            pos = next(
                i for i, r in enumerate(self.rows) if r["source"] == key and r["row"] == "17"
            )
            wrong = list(self.rows)
            # The first two groups remain valid before the gap, zero or reversal.
            third = next(
                i for i, r in enumerate(self.rows) if r["source"] == key and r["table"] == "3"
            )
            self.assertEqual(wrong[third - 1]["table"], "2")
            for bad in ("4", "0", "1"):
                wrong[third] = dict(self.rows[third], table=bad)
                with self.assertRaisesRegex(
                    ValueError, f"Broken source index {key} {wrong[third]['row']}$"
                ):
                    scope.check_inventory(wrong, self.targets, [])
            wrong = list(self.rows)
            wrong[pos] = dict(wrong[pos], id="F999")
            with self.assertRaisesRegex(ValueError, "Unmapped source .*" + key + " 17"):
                scope.check_inventory(wrong, self.targets, [])
        for value in (
            "ops/tests/test_air.py::Air.test_missing",
            "web/tests/airshortage.spec.ts::Not a registered scenario",
        ):
            with self.assertRaisesRegex(ValueError, "Missing executable test"):
                scope.check_inventory(
                    self.rows, self.targets, [self.evidence[0], {"id": "A001", "test": value}]
                )
        one = [v for v in self.evidence if v["id"] != "A004"]
        first = scope.release_checks(scope.selected(self.targets, "base"), one, [], "revision")
        self.assertEqual([v for v in first if "lacks a scenario" in v], ["A004 lacks a scenario"])
        without = [v for v in one if v["id"] != "F005"]
        missing = scope.release_checks(
            scope.selected(self.targets, "base"), without, [], "revision"
        )
        self.assertCountEqual(
            [v for v in missing if "lacks a scenario" in v],
            ["A004 lacks a scenario", "F005 lacks a scenario"],
        )

    def test_signoff_demands_one_complete_independent_decision_on_the_same_revision(self):
        goals = [r for r in self.targets if r["id"] in {"A001", "A017"}]
        a = dict(
            id="A001",
            reviewer="Independent reviewer",
            revision="new",
            outcome="verified",
            evidence="reference",
        )
        b = dict(a, id="A017", evidence="ground handling record")

        def pending(*records):
            return list(scope.release_checks(goals, self.evidence, records, "new"))

        self.assertEqual(pending(a, b), [])
        self.assertEqual(pending(a), ["A017 pending network verification"])
        self.assertEqual(
            pending(a, b, dict(b, outcome="declined")), ["A017 has multiple review decisions"]
        )
        self.assertEqual(
            pending(dict(a, outcome="pending"), a, b), ["A001 has multiple review decisions"]
        )
        self.assertEqual(pending(a, a, b), ["A001 has multiple review decisions"])
        self.assertEqual(pending(a, b, b), ["A017 has multiple review decisions"])
        for change in (
            dict(outcome="planned"),
            dict(reviewer=" \t"),
            dict(evidence=" "),
            dict(revision="previous"),
        ):
            self.assertEqual(pending(dict(a, **change), b), ["A001 pending business verification"])
            self.assertEqual(pending(a, dict(b, **change)), ["A017 pending network verification"])
        self.assertEqual(
            list(scope.release_checks(goals, [], [a, b], "new")), ["A001 lacks a scenario"]
        )

    def test_review_command_rejects_dirty_or_moving_heads_and_unregistered_decisions(self):
        start = ["reference_scope.py", "--scope", "base", "--release"]

        def verify():
            with patch("sys.argv", start), redirect_stdout(io.StringIO()):
                scope.main()

        with patch.object(
            run_evidence.subprocess, "check_output", return_value=" M business.py"
        ) as command:
            with self.assertRaisesRegex(ValueError, "clean checkout"):
                verify()
            self.assertIn("status", command.call_args.args[0])
        comparison = [(row, None, None) for row in self.rows]
        with (
            patch.object(scope, "fetch", return_value=comparison),
            patch.object(run_evidence, "revision", side_effect=["first", "second"]),
        ):
            with self.assertRaisesRegex(ValueError, "commit changed"):
                verify()
        with (
            TemporaryDirectory() as temp,
            patch.object(scope, "fetch", return_value=comparison),
            patch.object(run_evidence, "revision", return_value="same"),
        ):
            file = Path(temp) / "reviews.csv"
            header = "id,revision,outcome,reviewer,evidence\n"
            valid = "A001,same,verified,Reviewer,Location\n"
            other = "A004,same,verified,Reviewer,Another location\n"
            invalid = "Z888,same,verified,Reviewer,Location\n"
            start.extend(["--confirmations", str(file)])
            file.write_text(header + valid + other)
            with self.assertRaisesRegex(ValueError, "Open checks"):
                verify()
            for records in (invalid, valid + invalid, valid + invalid + other):
                file.write_text(header + records)
                with self.assertRaisesRegex(ValueError, "Unknown outcome"):
                    verify()

    def test_full_inventory_refuses_missing_network_and_stale_review_on_a_clean_commit(self):
        # Use fictional scope rows in a temporary directory. No decision is made on project data.
        with TemporaryDirectory() as folder:
            root = Path(folder)
            base = root / "scope"
            base.mkdir()
            tracks = [
                ("forwarding", "business"),
                ("billing", "business"),
                ("extension", "regional"),
                ("external", "network"),
            ]
            rows, goals, rules, scenarios = [], [], [], []
            for n, (source, (track, kind)) in enumerate(zip(INDEX, tracks, strict=True), 1):
                key = f"F{n:03}"
                rows.append(f"{source},1,1,{n:064x},{n + 10:064x},{key}\n")
                goals.append(f"{key},sample,example {n},owner,{track},{kind}\n")
                rules.append(f"{track},{kind},{key},sample {n}\n")
                if kind == "business":
                    scenarios.append(
                        f"{key},ops/tests/test_benchmark.py::Crosswalk.test_full_inventory_refuses_missing_network_and_stale_review_on_a_clean_commit\n"
                    )
            for file, header, body in [
                ("sources", "source,row,table,label,content,id", rows),
                ("outcomes", "id,domain,goal,role,track,type", goals),
                ("rules", "track,type,ids,reason", rules),
                ("evidence", "id,test", scenarios),
            ]:
                (base / (file + ".csv")).write_text(header + "\n" + "".join(body))
            comparison = [(row, None, None) for row in scope.read_csv(base / "sources.csv")]
            signoff = root / "synthetic.csv"
            header = "id,revision,outcome,reviewer,evidence\n"
            local = [f"F00{i},sample,verified,Fixture,Local {i}\n" for i in range(1, 4)]
            net = "F004,sample,verified,Fixture,Network fixture\n"
            args = [
                "reference_scope.py",
                "--scope",
                "all",
                "--release",
                "--confirmations",
                str(signoff),
            ]
            with (
                patch.object(scope, "BASE", base),
                patch.object(scope, "BASIS", dict.fromkeys(INDEX, 1)),
                patch.object(scope, "REQUIRED", {"F": 4}),
                patch.object(scope, "fetch", return_value=comparison),
                patch.object(run_evidence, "revision", return_value="sample"),
                redirect_stdout(io.StringIO()),
            ):
                with patch("sys.argv", ["reference_scope.py", "--render"]):
                    scope.main()
                with patch("sys.argv", args):
                    for extra in [
                        "",
                        net.replace("sample", "old"),
                        net.replace("verified", "pending"),
                    ]:
                        signoff.write_text(header + "".join(local) + extra)
                        with self.assertRaisesRegex(
                            ValueError, "^Open checks: 1\\nF004 pending network verification$"
                        ):
                            scope.main()
                    signoff.write_text(header + "".join(local[1:]) + net)
                    with self.assertRaisesRegex(
                        ValueError, "^Open checks: 1\\nF001 pending business verification$"
                    ):
                        scope.main()
                    signoff.write_text(header + "".join(local) + net)
                    self.assertIsNone(scope.main())

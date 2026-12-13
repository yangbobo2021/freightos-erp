# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Verify operational evidence through the inbox, supplemental mail, and workbench."""

import io
import json
from contextlib import redirect_stdout
from unittest.mock import patch

from django.test import SimpleTestCase

from ops.movement import Direction, Mode
from scripts import check_intake

from .test_correspondence import IntakeCase, upload


class IntakeEvidence(IntakeCase):
    def test_totals_trace_back_to_text_and_attachment(self):
        mail = self.send(
            dict(
                subject="Measurements",
                body="Chargeable weight: 1200 kg\nGross weight (lbs): 1,000\n20 CTNS × 50 lb each",
                file=upload("volume.txt", "尺寸待补\nVolume: 45 ft³\nN.W.: 882 lbs"),
            )
        )
        self.assertEqual(mail["fields"], dict(weight="453.592", volume="1.274", packages="20"))
        proof = mail["candidates"]["weight"][0]
        self.assertEqual(
            proof,
            dict(
                source="body",
                line=2,
                fragment="Gross weight (lbs): 1,000",
                amount="1,000",
                unit="lbs",
                value="453.592",
            ),
        )
        old = mail["attachments"][0]
        first = mail["candidates"]["volume"][0]
        self.assertEqual(first["line"], 2)
        self.assertEqual(first["checksum"], old["checksum"])
        self.assertEqual(first["fragment"], "Volume: 45 ft³")
        result = self.send(
            dict(
                evidence="Replacement",
                file=upload("volume.txt", "Volume: 1.274 CBM"),
                replaces=[old["id"]],
            ),
            f"inbox/{mail['id']}/reply",
            200,
            1,
        )
        latest = result["candidates"]["volume"]
        self.assertEqual(len(latest), 1)
        self.assertEqual(latest[0]["edition"], 1)
        self.assertNotEqual(latest[0]["checksum"], old["checksum"])
        self.assertFalse(result["conflicts"])
        self.assertEqual(result["candidates"]["weight"], [proof])

    def test_confirm_distinct_totals_in_one_body_before_review(self):
        mail = self.create(
            "inbox",
            dict(self.letter, body=self.letter["body"] + "\n更正，毛重 105 kg\nVolume: 2.3"),
        )
        path = f"inbox/{mail['id']}"
        mail = self.call("get", f"inbox/{mail['id']}")
        self.assertEqual(mail["conflicts"], ["weight"])
        weights = mail["candidates"]["weight"]
        self.assertEqual([(w["line"], w["value"]) for w in weights], [(3, "100"), (4, "105")])
        self.assertEqual(mail["candidates"]["volume"][0]["assumed"], "m³")
        fields = {**mail["fields"], "weight": "105"}
        self.call("post", path + "/review", dict(fields=fields), 400, 1)
        ok = self.call("post", path + "/review", dict(fields=fields, confirmed=["weight"]), 200, 1)
        self.assertEqual(ok["fields"], fields)
        self.assertEqual(ok["candidates"]["weight"], weights)
        self.assertEqual(
            self.create("briefs", dict(source=ok["id"]))["brief"]["facts"]["weight"], "105"
        )

    def test_no_partial_numbers_or_billing_weights(self):
        mail = self.create(
            "inbox",
            dict(
                subject="Measurements unavailable",
                body=(
                    "Minimum 45 kg, per box 12 kg, 230 kg chargeable, 30 kg / box\n"
                    "Gross: 8.7777kg, minus -9 kg, 6~8件, 5 kg ea., 3件/箱\n"
                    "毛重: 20-25 吨，体积: 1,2 cbm，计费重量：30 kg，单件体积0.02方\n"
                    "Gross weight (lb): 220 kg\nVolume: 10 ft²\nPackages: 2147483648\n"
                    "毛重：12斤，毛重-20千克，净重15 kg，每件重量60 kg，体积重：28.4kg"
                ),
            ),
        )
        self.assertEqual(mail["fields"], {})
        self.assertEqual(mail["candidates"], {})

    def test_equivalent_reports_and_many_corrections(self):
        body = "\n".join(
            [
                "ＧＷ：１５００ｇ",
                "毛重 1.5 千克",
                "Gross weight (kg): 1.500",
                *[f"Packages: {n}" for n in range(1, 18)],
            ]
        )
        mail = self.create("inbox", dict(subject="Updated counts", body=body))
        mail = self.call("get", f"inbox/{mail['id']}")
        self.assertEqual(mail["conflicts"], ["packages"])
        weights = mail["candidates"]["weight"]
        self.assertEqual(len(weights), 1)
        self.assertEqual(weights[0]["amount"], "１５００")
        self.assertEqual(weights[0]["fragment"], "ＧＷ：１５００ｇ")
        rows = mail["candidates"]["packages"]
        self.assertEqual(len(rows), 12)
        self.assertTrue(rows[-1]["truncated"])
        self.assertEqual(mail["body"], body)

    def test_air_subject_resolves_body_codes_and_source_locations(self):
        mail = self.send(
            dict(
                subject="Air freight export",
                body="Flight request\nPVG via DOH to LHR",
                file=upload("amend.txt", "Destination: FRA"),
            )
        )
        result = self.call("get", f"inbox/{mail['id']}")
        self.assertEqual(result["fields"]["origin"], "CNPVG")
        self.assertEqual(result["conflicts"], ["destination"])
        self.assertEqual(
            [(r["value"], r["source"], r["line"]) for r in result["candidates"]["destination"]],
            [("GBLHR", "body", 2), ("DEFRA", "amend.txt", 1)],
        )
        self.assertEqual(result["candidates"]["mode"][0]["source"], "subject")

    def test_separate_goods_from_addresses_and_human_review_classes(self):
        mail = self.create(
            "inbox",
            dict(
                subject="海运出口",
                body="发货人：上海冷链有限公司\n收货人：Lima Import & Export\n货类：危险品",
            ),
        )
        self.assertEqual(
            mail["fields"],
            {
                "mode": "ocean",
                "direction": "export",
                "shipper": "上海冷链有限公司",
                "consignee": "Lima Import & Export",
                "category": "hazardous",
            },
        )
        self.assertEqual(mail["candidates"]["category"][0]["line"], 3)
        self.assertFalse(mail["reviewed_by"])

    def test_combined_mode_uses_leg_context_but_respects_alternatives(self):
        route = self.create(
            "inbox", dict(subject="多式联运", body="铁路和公路，起运地宁波；目的地汉堡")
        )
        self.assertEqual(
            route["fields"], dict(origin="CNNGB", destination="DEHAM", mode="multimodal")
        )
        other = self.create("inbox", dict(subject="Other options", body="多式联运或空运"))
        self.assertEqual([v["value"] for v in other["candidates"]["mode"]], ["multimodal", "air"])


class AnnotatedLetters(SimpleTestCase):
    def test_both_local_evidence_paths_across_modes_and_directions(self):
        expected = []
        for name, count in [("intake.jsonl", 54), ("second-intake.jsonl", 36)]:
            with self.subTest(corpus=name):
                example = check_intake.DEFAULT.with_name(name)
                rows = [
                    json.loads(line) for line in example.read_text(encoding="utf-8").splitlines()
                ]
                self.assertEqual(len(rows), count)
                expected.extend(row["expect"] for row in rows)
                report = io.StringIO()
                with (
                    redirect_stdout(report),
                    patch("sys.argv", ["cli", str(example), "--details", "--strict"]),
                ):
                    result = check_intake.main()
                self.assertEqual(result, 0, report.getvalue())
                self.assertIn(f"Exact {count}/{count}", report.getvalue())

        self.assertTrue(set(Mode.values) <= {e.get("mode") for e in expected})
        self.assertTrue(set(Direction.values) <= {e.get("direction") for e in expected})

    def test_report_does_not_disclose_original_or_labels(self):
        secret = "Sensitive material"
        bad = json.dumps(
            dict(
                id=secret,
                text=f"Goods: {secret}",
                expect={"goods": "Another name", "weight": "300"},
            )
        )
        out = io.StringIO()
        with (
            patch.object(check_intake.Path, "open", return_value=io.StringIO(bad)),
            redirect_stdout(out),
            patch("sys.argv", ["cli", "--details", "--strict"]),
        ):
            result = check_intake.main()
        self.assertEqual(result, 1)
        self.assertIn("goods/wrong", out.getvalue())
        self.assertIn("weight/missed", out.getvalue())
        self.assertNotIn(secret, out.getvalue())
        self.assertNotIn("Another name", out.getvalue())

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Verify operational evidence through the inbox, supplemental mail, and workbench."""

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

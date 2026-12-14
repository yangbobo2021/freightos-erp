# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Verify operational evidence through the inbox, supplemental mail, and workbench."""

import io
import json
from contextlib import redirect_stdout
from datetime import timedelta
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from ops.models import Audit, Enquiry, Quote, Shipment, Task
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


class PricingEvidence(IntakeCase):
    def setUp(self):
        super().setUp()
        self.create("rates", dict(self.price, transit_days=2, valid_from=str(self.today)))
        self.text = (
            self.letter["subject"]
            + "\n"
            + self.letter["body"]
            + "\n体积：0.5 CBM\n更正，毛重 120 磅"
        )
        self.prompt = dict(text=self.text, customer=self.client_org["id"])

    def test_paste_holds_disputed_mass_until_manual_repricing(self):
        prompt = dict(self.prompt, text=self.text + "\n更正，体积：0.8 CBM")
        original = self.create("briefs", prompt)
        plan = original["brief"]
        self.assertEqual(plan["block"], "conflict")
        self.assertCountEqual(plan["conflicts"], ["weight", "volume"])
        self.assertNotIn("volume", plan["facts"])
        self.assertFalse(plan["offers"])
        self.assertEqual(
            [v["fragment"] for v in plan["source_values"]["volume"]],
            ["体积：0.5 CBM", "体积：0.8 CBM"],
        )
        self.assertEqual(plan["actions"], [])
        self.assertNotIn("weight", plan["facts"])
        self.assertEqual(
            [v["fragment"] for v in plan["source_values"]["weight"]],
            ["毛重：100 kg", "毛重 120 磅"],
        )
        path = "briefs/" + str(original["id"])
        self.call("post", path + "/execute", dict(choice="collect"), 400, 1)
        self.assertFalse(Enquiry.objects.exists() or Task.objects.exists())
        partial = self.create(
            path + "/replan", dict(prompt, fields={"weight": "54.431"}), version=1
        )
        held = partial["brief"]
        self.assertEqual(held["conflicts"], ["volume"])
        self.assertEqual(held["facts"]["weight"], "54.431")
        self.assertNotIn("volume", held["facts"])
        self.assertEqual(held["block"], "conflict")
        self.assertFalse(held["actions"] or held["offers"])
        mid = f"briefs/{partial['id']}"
        self.call("post", mid + "/execute", dict(choice="collect"), 400, partial["version"])
        self.assertFalse(
            Enquiry.objects.exists() or Quote.objects.exists() or Task.objects.exists()
        )
        child = self.create(
            mid + "/replan",
            dict(prompt, fields={"weight": "54.431", "volume": "0.8"}),
            version=partial["version"],
        )
        b = child["brief"]
        self.assertEqual(b["changes"]["weight"], [None, "54.431"])
        self.assertEqual(b["changes"]["volume"], [None, "0.8"])
        self.assertEqual(b["sources"]["volume"], "user")
        self.assertEqual(b["sources"]["weight"], "user")
        self.assertFalse(b["conflicts"])
        self.assertEqual(b["offers"][0]["carrier"], "Sun")
        self.assertFalse(Enquiry.objects.exists() or Quote.objects.exists())
        choice = b["actions"][0]["key"]
        self.call("post", path + "/execute", dict(choice=choice), 409, 2)
        done = self.call("post", f"briefs/{child['id']}/execute", dict(choice=choice), 200, 1)
        self.assertEqual(done["state"], "done")
        self.assertFalse(Shipment.objects.exists())
        mail = Enquiry.objects.get()
        self.assertEqual(mail.fields["weight"], "54.431")
        self.assertEqual(len(mail.candidates["weight"]), 2)
        self.assertEqual(len(mail.candidates["origin"]), 1)
        proof = Audit.objects.get(action="review", resource="enquiry", target=mail.pk)
        self.assertCountEqual(proof.changes["confirmed"], ["weight", "volume"])
        self.assertEqual(proof.changes["manual"]["volume"], [None, "0.8"])
        self.assertEqual(mail.fields["volume"], "0.8")
        self.assertEqual(len(mail.candidates["volume"]), 2)
        self.assertEqual(proof.changes["manual"]["weight"], [None, "54.431"])
        q = Quote.objects.get()
        self.assertEqual(q.state, "draft")
        self.assertEqual(str(q.weight), "54.431")
        self.assertEqual(str(q.volume), "0.800")

    def test_source_correction_requires_inbox_review_even_when_overridden(self):
        mail = self.create("inbox", dict(self.letter, body=self.text))
        brief = self.create("briefs", dict(source=mail["id"], fields=dict(weight="100")))["brief"]
        self.assertEqual(brief["block"], "conflict")
        self.assertFalse(brief["offers"])
        self.assertFalse(brief["actions"])
        self.assertFalse(Quote.objects.exists())

    def test_explicit_delivery_replaces_old_date_and_excludes_invoice_terms(self):
        past = str(self.today - timedelta(days=4))
        first = str(self.today + timedelta(days=1))
        last = str(self.today + timedelta(days=7))
        terms = self.letter["body"] + f"\nInvoice payment due {past}\nVolume 0.7 CBM"
        reply = self.create("inbox", dict(self.letter, body=terms))
        clean = self.create("briefs", dict(source=reply["id"]))["brief"]
        self.assertIsNone(clean["deadline"])
        self.assertTrue(clean["actions"])
        moved = dict(
            self.prompt,
            text=self.text + f"\nDelivery by {first} changed to {last}",
            fields={"weight": "100"},
        )
        blocked = self.create("briefs", moved)["brief"]
        self.assertEqual(blocked["conflicts"], ["deliver_by"])
        self.assertIsNone(blocked["deadline"])
        revised = dict(moved, fields={"weight": "100", "deliver_by": last})
        plan = self.create("briefs", revised)["brief"]
        self.assertEqual(plan["deadline"], last)
        self.assertTrue(plan["offers"][0]["eligible"])
        urgent = self.create("briefs", dict(revised, deadline=first))["brief"]
        self.assertEqual(urgent["deadline"], first)
        self.assertEqual(urgent["block"], "deadline")

    def test_independent_deadline_and_service_preference(self):
        latest = str(self.today + timedelta(days=8))
        for label in ("最晚到达", "Delivery by", "Arrival date"):
            for goal, strategy in (
                ("", "balanced"),
                ("最快优先", "speed"),
                ("不能晚到", "reliability"),
                ("lowest cost", "cost"),
            ):
                request = dict(
                    self.prompt,
                    text=self.letter["subject"] + "\n" + label + " " + latest + "\n" + goal,
                )
                report = self.create("briefs", request)["brief"]
                with self.subTest(label=label, goal=goal):
                    self.assertEqual(report["deadline"], latest)
                    self.assertEqual(report["objective"]["strategy"], strategy)
                    self.assertEqual(
                        report["objective"]["source"], "instruction" if goal else "default"
                    )

    @override_settings(OPENAI_API_KEY="contract-test-only")
    @patch(
        "ops.assistant.model_response",
        return_value={
            "items": [dict(field="weight", value="100", quote="毛重：100 kg", certainty="explicit")]
        },
    )
    def test_model_cannot_resolve_disputes_or_undo_a_reviewed_omission(self, model):
        self.call("post", "team", {"action": "ai", "active": True})
        reading = self.call("post", "studio/read", dict(text=self.text, use_model=True))
        held = self.create("briefs", dict(self.prompt, reading=reading["reading"]))["brief"]
        self.assertEqual(held["block"], "conflict")
        self.assertNotIn("weight", held["facts"])
        self.assertEqual(held["model_checks"]["weight"]["decision"], "conflict")
        mail = self.create("inbox", self.letter)
        path = "inbox/" + str(mail["id"])
        fields = {k: v for k, v in mail["fields"].items() if k != "weight"}
        self.call(
            "post", path + "/review", dict(fields=fields, customer=self.client_org["id"]), 200, 1
        )
        reading = self.call("post", "studio/read", dict(source=mail["id"], use_model=True))
        plan = self.create("briefs", dict(source=mail["id"], reading=reading["reading"]))["brief"]
        self.assertNotIn("weight", plan["facts"])
        self.assertFalse(plan["offers"])
        self.assertEqual(plan["model_checks"]["weight"]["decision"], "verified")
        self.assertEqual(model.call_count, 2)


class TextTables(IntakeCase):
    grid = "Goods\tPackages\tGross weight (lb)\tCBM\nOne\t2\t100\t0.45\nTwo\t1\t50\t0.30\n"
    total = "Total\t3\t150\t0.75"
    prompt = "空运出口 PVG→FRA 普货 1 x LOOSE\n品名：展示样品\n"

    def test_checked_textual_total_uses_the_same_rounding_as_a_sheet(self):
        original = self.grid + self.total
        mail = self.send(
            dict(
                subject="Air export",
                body=self.prompt + original,
                file=upload("reference.csv", original.replace("\t", ",")),
            )
        )
        row = self.call("get", f"inbox/{mail['id']}")
        self.assertFalse(row["conflicts"])
        self.assertEqual(
            row["table_notes"],
            [
                dict(
                    source="body",
                    first=3,
                    last=6,
                    status="checked",
                    fields=["packages", "weight", "volume"],
                )
            ],
        )
        for key, value in (("weight", "68.039"), ("packages", "3"), ("volume", "0.750")):
            proof = row["candidates"][key]
            self.assertEqual(proof[0]["value"], value)
            self.assertEqual(proof[0]["fragment"], self.total)
            self.assertEqual(proof[0]["line"], 6)
            self.assertEqual(proof[1]["value"], value)
            self.assertTrue(proof[1]["loadsheet"])
        plan = self.create("briefs", dict(source=mail["id"]))["brief"]
        self.assertEqual(plan["block"], "loadsheet")
        self.assertEqual(plan["table_notes"], row["table_notes"])

    def test_incomplete_and_conflicting_tables_do_not_supply_shipment_totals(self):
        lines = (
            "A13-2543     30 CTNS     734.76 kg    71.04 CBM    HKHKG    NLRTM\n"
            "A13-2544     30 CTNS     734.76 kg    71.04 CBM    HKHKG    NLRTM"
        )
        for text, issue in [
            (self.grid, "missing"),
            (self.grid + "Total\t4\t150\t0.75", "check"),
            (self.grid + "Total\t3\t=F2+F3\t0.75", "check"),
            (self.grid + self.total + "\n\n" + self.grid + self.total, "multiple"),
            (lines, "unlabelled"),
            (
                "Description of goods    Gross weight    Net weight    CBM    Number of packages\nLamps    297    275.5    1.34    10",
                "missing",
            ),
            ("品名  件数  毛重公斤\n" + "衣服  2  50\n" * 252 + "合计  504  12600", "limit"),
        ]:
            with self.subTest(issue=issue):
                plan = self.create("briefs", dict(text=self.prompt + text, as_enquiry=True))[
                    "brief"
                ]
                self.assertEqual(plan["table_notes"][0]["status"], issue)
                self.assertEqual(plan["facts"]["goods"], "展示样品")
                self.assertEqual(plan["facts"]["destination"], "DEFRA")
                self.assertFalse(set(("weight", "volume", "packages")) & plan["facts"].keys())

    def test_replaced_text_attachment_no_longer_displays_obsolete_totals(self):
        mail = self.send(
            dict(subject="Air export", body=self.prompt, file=upload("items.txt", self.grid))
        )
        path = f"inbox/{mail['id']}"
        original = self.call("get", path)
        self.assertEqual(original["table_notes"][0]["status"], "missing")
        revised = self.send(
            dict(
                body="Corrected totals",
                evidence="Client replacement",
                replaces=[mail["attachments"][0]["id"]],
                file=upload("final.txt", self.grid + self.total),
            ),
            path + "/reply",
            200,
            1,
        )
        self.assertEqual(len(revised["table_notes"]), 1)
        note = revised["table_notes"][0]
        self.assertEqual(
            (note["source"], note["edition"], note["status"]), ("final.txt", 1, "checked")
        )
        self.assertEqual(revised["fields"]["weight"], "68.039")

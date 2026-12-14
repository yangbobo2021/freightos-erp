# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exercise file handling through the staff API and forwarding records."""

from hashlib import sha256
from io import BytesIO

from openpyxl import Workbook

from ops.loadsheet.manifest import COLUMNS
from ops.models import Attachment, Audit, CargoLine, Document, Quote, Shipment

from .test_correspondence import IntakeCase, upload

CSV = """品名,箱数,包装方式,原产国,单箱毛重(kg),单件长厘米,每箱宽(mm),高度米,单元序号
展示样品,3,CTN,CN,20,30,500,1,1
展示样品,2,BOX,JP,20,30,500,1,1
合计,5,,,100,,,,
"""


def excel(rows, extra=None):
    book = Workbook()
    sheet = book.active
    sheet.title = "Ship 1"
    for row in rows:
        sheet.append(row)
    if extra:
        extra(book)
    out = BytesIO()
    book.save(out)
    return out.getvalue()


class Sheets(IntakeCase):
    def send_grid(self, raw=CSV, name="packing.csv", **kwargs):
        return self.send({**self.letter, "file": [upload(name, raw)], **kwargs})

    def mail_details(self, item):
        file = item["attachments"][-1]
        grid = file["loadsheet"]
        path = f"inbox/{item['id']}"
        proof = self.call("get", path + "/preview", dict(id=file["id"]))["loadsheet"]
        self.assertEqual(proof["digest"], grid["digest"])
        self.assertEqual(proof["checksum"], file["checksum"])
        self.assertNotIn("lines", grid)
        return path, proof

    def checked(self, item, **kwargs):
        return {
            "fields": item["fields"],
            "customer": self.client_org["id"],
            "checked_sheets": [
                file["loadsheet"]["digest"]
                for file in item["attachments"]
                if not file["replaced_by"] and file["loadsheet"]
            ],
            **kwargs,
        }

    def test_air_intake_requires_checked_sheet_for_ai_pricing_and_document(self):
        self.create("rates", dict(self.price, valid_from=str(self.today), transit_days=2))
        mail = self.send_grid()
        path, proof = self.mail_details(mail)
        prompt = dict(source=mail["id"])
        self.assertTrue(proof["usable"])
        self.assertEqual(proof["totals"], dict(packages=5, weight="100.000", volume="0.750"))
        self.assertEqual(proof["reported"], dict(packages=5, weight="100.000"))
        self.assertEqual(proof["missing"], [])
        self.assertEqual(proof["lines"][0]["raw"]["width_cm"], "500")
        self.assertEqual(proof["lines"][0]["values"]["width_cm"], "50.00")
        self.assertEqual(proof["lines"][0]["cube"], "0.450")
        self.assertEqual(proof["lines"][1]["values"]["weight"], "40.000")
        self.assertEqual(mail["fields"]["weight"], "100")
        self.assertEqual(mail["fields"]["packages"], "5")
        self.assertEqual(mail["fields"]["quantity"], "1")
        self.assertEqual(mail["fields"]["volume"], "0.750")
        self.assertEqual(mail["candidates"]["packages"][0]["loadsheet"], proof["digest"])
        self.assertIn("2–3", mail["candidates"]["weight"][1]["source"])
        plan = self.create("briefs", prompt)["brief"]
        self.assertEqual(plan["block"], "loadsheet")
        self.assertEqual(plan["sources"]["weight"], "loadsheet")
        self.assertEqual(plan["sheet_sources"]["weight"][0]["digest"], proof["digest"])
        self.assertEqual(plan["actions"], [])
        self.call("post", path + "/review", self.checked(mail, checked_sheets=[]), 400, 1)
        self.call("post", path + "/review", self.checked(mail, checked_sheets=["wrong"]), 400, 1)
        self.call("post", path + "/review", self.checked(mail), 200, 1)
        self.assertEqual(Audit.objects.get(action="review").changes["sheets"][0]["changed"], [])
        blocked = self.create("briefs", dict(**prompt, fields={"weight": "1"}))["brief"]
        self.assertEqual(blocked["block"], "loadsheet")
        good = self.create("briefs", prompt)
        self.assertEqual(len(good["brief"]["offers"]), 1, good["brief"])
        result = self.call(
            "post",
            f"briefs/{good['id']}/execute",
            dict(choice=good["brief"]["actions"][0]["key"]),
            200,
            1,
        )
        quote = Quote.objects.get(pk=result["quote"])
        self.assertEqual(str(quote.volume), "0.750")
        self.assertEqual(quote.cargo_snapshot["packages"], "5")
        final = f"quotes/{quote.pk}"
        self.call("post", final + "/review", dict(decision="approved"), 200, 1)
        self.create(final + "/accept", dict(evidence="Original confirmed"), version=2)
        job = Shipment.objects.get()
        self.assertEqual(job.packages, 5)
        self.assertEqual(str(job.volume), "0.750")
        self.assertFalse(CargoLine.objects.exists())
        doc = Document.objects.get()
        self.assertEqual(doc.loadsheet["digest"], proof["digest"])
        self.assertEqual(doc.fields, dict(packages="5", weight="100.000", volume="0.750"))
        detail = self.call("get", f"documents/{doc.pk}/packing")
        self.assertIn("review", detail.pop("transfer")["blocked"])
        self.assertEqual(detail, proof)
        self.assertIsNone(doc.reviewed_by_id)

    def test_imperial_excel_and_physical_line_numbers(self):
        rows = [
            ["Packing list", None, "Lumen"],
            [
                "Description",
                "No of ctns",
                "G.W. (LB/CTN)",
                "Net Weight",
                "L (in)",
                "W (ft)",
                "H (in)",
                "CBM",
            ],
            ["Coats", 3, 1, "2 lb", 12, 1, 12, ".085"],
            [],
            ["Samples", 2, 1, "750 g", 12, 1, 12, ".057"],
            ["Grand Total", 5, 5, None, None, None, None, 0.142],
        ]
        raw = excel(rows)
        item = self.send_grid(raw, "list.xlsx", body="2 lots")
        _, proof = self.mail_details(item)
        self.assertTrue(proof["usable"], proof["problems"])
        self.assertEqual(proof["checksum"], sha256(raw).hexdigest())
        self.assertEqual(proof["sheet"], "Ship 1")
        self.assertEqual(proof["header"], 2)
        self.assertEqual(proof["total_row"], 6)
        self.assertEqual(proof["reported_raw"]["weight"], "5")
        self.assertEqual(
            proof["totals"], dict(packages=5, weight="2.268", net="1.657", volume="0.142")
        )
        self.assertEqual([row["row"] for row in proof["lines"]], [3, 5])
        expected = [
            ("Coats", 3, "2 lb", "1.361", "0.907", "0.085"),
            ("Samples", 2, "750 g", "0.907", "0.750", "0.057"),
        ]
        for row, (item_name, pieces, source, gross, net, volume) in zip(
            proof["lines"], expected, strict=True
        ):
            self.assertEqual(row["raw"]["net"], source)
            self.assertEqual(row["raw"]["goods"], item_name)
            self.assertEqual(row["raw"]["packages"], str(pieces))
            self.assertEqual(
                row["values"],
                dict(
                    goods=item_name,
                    packages=pieces,
                    weight=gross,
                    net=net,
                    volume=volume,
                    length_cm="30.48",
                    width_cm="30.48",
                    height_cm="30.48",
                ),
            )
        self.assertEqual(proof["missing"], ["package_type", "country", "unit"])
        self.assertEqual(item["fields"]["weight"], "2.268")
        self.use(self.owner, self.remote)
        self.call("get", f"inbox/{item['id']}/preview", dict(id=item["attachments"][0]["id"]), 404)

    def test_correction_retains_evidence_and_rechecks_only_current_files(self):
        item = self.send_grid()
        path, old = self.mail_details(item)
        current = self.call("post", path + "/review", self.checked(item), 200, 1)
        raw = CSV.replace(",2,BOX", ",4,BOX").replace("合计,5,,,100", "合计,7,,,140")
        amended = self.send(
            dict(
                file=upload("packing.csv", raw),
                replaces=[current["attachments"][0]["id"]],
                evidence="Customer revision",
            ),
            path + "/reply",
            200,
            2,
        )
        _, proof = self.mail_details(amended)
        self.assertNotEqual(old["digest"], proof["digest"])
        self.assertCountEqual(amended["conflicts"], ["packages", "volume", "weight"])
        self.assertEqual(
            self.create("briefs", dict(source=item["id"]))["brief"]["block"], "conflict"
        )
        data = self.checked(amended, confirmed=amended["conflicts"])
        self.call("post", path + "/review", data, 400, 3)
        data["fields"].update(packages="7", weight="140", volume="1.05")
        self.call("post", path + "/review", dict(data, checked_sheets=[old["digest"]]), 400, 3)
        updated = self.call("post", path + "/review", data, 200, 3)
        self.assertEqual(updated["fields"]["packages"], "7")
        self.assertEqual(updated["attachments"][0]["loadsheet"]["digest"], old["digest"])
        self.assertEqual(updated["attachments"][1]["loadsheet"]["digest"], proof["digest"])
        self.assertEqual(
            len(Audit.objects.filter(action="review").latest("id").changes["sheets"]), 1
        )

    def test_no_guess_on_units_totals_or_incomplete_records(self):
        for case, code in [
            ("A;1;20 lb;1", "unit"),
            ("A;1;20;1\nTotal;5;3;1", "total"),
            ("A;1;20;1\nSubtotal;1;20;1", "subtotal"),
            ("A;1;20;1\nB;2;;1", "missing"),
            ("A;0;20;1", "range"),
            ("A;1.2;20;1", "number"),
            ("A;1;20;1\n合计;1;20;1\nB;1;20;1", "trailing"),
            ("A;1;=20;1", "formula"),
            ("A;1;20;1\n" * 251, "limit"),
            ("A;1;20;1\n商品;件数;毛重公斤;CBM", "multiple"),
        ]:
            with self.subTest(code=code):
                item = self.send_grid("品名;件数;毛重公斤;CBM\n" + case, body="Review pending")
                _, proof = self.mail_details(item)
                self.assertFalse(proof["usable"])
                self.assertIn(code, [problem["code"] for problem in proof["problems"]])
                self.assertNotIn("weight", item["fields"])
                self.assertNotIn("packages", item["fields"])
                self.assertNotIn("volume", item["fields"])
        self.call("post", f"inbox/{item['id']}/review", self.checked(item), 400, 1)
        self.call(
            "post",
            f"inbox/{item['id']}/review",
            self.checked(item, sheet_note="Obtained revised numbers from sender."),
            200,
            1,
        )

    def test_do_not_count_unmarked_footer_as_a_third_cargo_line(self):
        raw = "Goods,Boxes,G.W (lb),CBM\nA,1,1,.25\nB,2,4,.50\n,3,5,.75"
        item = self.send_grid(raw, body="Review totals")
        _, proof = self.mail_details(item)
        self.assertEqual(proof["count"], 2)
        self.assertEqual(proof["totals"]["packages"], 3)
        self.assertEqual(proof["total_row"], 4)
        self.assertEqual(proof["problems"][0]["code"], "unlabelled")
        self.assertFalse(proof["usable"])
        self.assertNotIn("packages", item["fields"])

    def test_excel_formula_hidden_multiple_sheets_and_duplicate_headers(self):
        def hidden(book):
            book.active.row_dimensions[2].hidden = True

        def multiple(book):
            sheet = book.create_sheet("Repeat")
            sheet.append(["Packages", "Gross Weight"])
            sheet.append([2, "12 kg"])

        for change, column, last, code in [
            (hidden, "CBM", 1, "hidden"),
            (multiple, "CBM", 1, "multiple"),
            (None, "CBM", "=SUM(C2:C3)", "formula"),
            (None, "GW kg", 22, "duplicate"),
            (None, "Volume (pints)", 3, "unit"),
            (None, "Net kg", 35, "gross"),
        ]:
            with self.subTest(code=code):
                book = excel([["件数", "毛重公斤", column], [1, 22, last], [2, 12, 1]], change)
                _, proof = self.mail_details(self.send_grid(book, "check.xlsx"))
                self.assertFalse(proof["usable"])
                self.assertIn(code, [p["code"] for p in proof["problems"]])

    def test_dimensions_precision_and_portal_templates(self):
        for row, code in [
            ("1,10,10,10,2", "cube"),
            ("1,10,10,,2", "dimensions"),
            ("1,10.001,10,10,2", "dimension"),
        ]:
            item = self.send_grid("件数,长厘米,宽厘米,高厘米,立方米\n" + row)
            _, proof = self.mail_details(item)
            self.assertIn(code, [p["code"] for p in proof["problems"]])
        for titles in (list(COLUMNS.values()), list(COLUMNS)):
            row = [1, "Proof", "P1", "general", "cn", "Box", 4, 20, None, None, 50, 100, 50]
            item = self.send_grid(excel([titles, row]), "packing.xlsx")
            _, proof = self.mail_details(item)
            self.assertTrue(proof["usable"], proof)
            self.assertEqual(proof["totals"]["volume"], "1.000")
        raw = "品名\t件数\t毛重\t体积\n手套\t2\t1 kg\t1 ft³\n衣服\t1\t2000 g\t1000000 cm³".encode(
            "gb18030"
        )
        _, proof = self.mail_details(self.send_grid(raw))
        self.assertEqual(proof["totals"], dict(packages=3, weight="3.000", volume="1.028"))

    def test_source_changed_before_confirmation(self):
        item = self.send_grid()
        Attachment.objects.update(data=CSV.replace(",3,", ",4,").encode())
        self.call("post", f"inbox/{item['id']}/review", self.checked(item), 409, 1)
        self.assertFalse(Audit.objects.filter(action="review").exists())


PACKING = """Goods,Packages,Gross weight (kg),Net kg,CBM,Marks,Country,Package type,Unit
Wool,3,60,45,0.45,A,CN,Box,1
Fabric,2,40,29,0.3,B,,,
"""


class Transfer(IntakeCase):
    def job(self, **extra):
        data = dict(
            origin="CNPVG",
            destination="DEFRA",
            mode="air",
            direction="import",
            customer=self.client_org["id"],
            equipment="LOOSE",
            quantity=2,
            goods="Textiles",
            weight="100",
            volume="0.75",
            packages=5,
        )
        return self.create("shipments", dict(data, **extra))

    def form(self, raw=PACKING, kind="packing", **job_data):
        job = self.job(**job_data)
        doc = self.send(
            dict(shipment=job["id"], kind=kind, file=upload("list.csv", raw)), "documents"
        )
        self.doc = doc
        self.path = f"documents/{doc['id']}"
        summary = doc["loadsheet"]
        self.review = dict(fields=doc["fields"], checked_sheets=[summary["digest"]])
        self.draft = dict(
            job_version=job["version"],
            source=summary["digest"],
            evidence="Packing original reconciled",
        )
        self.key = f"shipments/{job['id']}"
        return job

    def confirm(self):
        self.call("post", self.path + "/review", self.review, 200, 1)

    def preview(self, code=200, **kwargs):
        return self.call("post", self.path + "/prepare_cargo", dict(self.draft, **kwargs), code, 2)

    def adopt(self, proof, code=200, version=2, **kwargs):
        return self.call(
            "post",
            self.path + "/adopt",
            dict(self.draft, digest=proof["digest"], **kwargs),
            code,
            version,
        )

    def test_fill_in_blanks_and_preserve_original_cargo_link(self):
        from uuid import uuid4

        job = self.form()
        self.assertEqual(self.doc["fields"], dict(packages="5", weight="100.000", volume="0.750"))
        self.draft.update(
            defaults=dict(country="nl", unit=1, package_type="CTN"), rows={"3": {"unit": 2}}
        )
        self.call("post", self.path + "/prepare_cargo", self.draft, 400, 1)
        self.call("post", self.path + "/review", dict(fields=self.doc["fields"]), 400, 1)
        self.confirm()
        proof = self.preview()
        self.assertEqual(proof["rows"], [2, 3])
        self.assertEqual(proof["lines"][0]["country"], "CN")
        self.assertEqual(proof["lines"][1]["country"], "NL")
        self.assertEqual(proof["lines"][1]["unit"], 2)
        self.assertEqual(len(proof["changes"]), 1)
        self.assertFalse(CargoLine.objects.exists())
        for rows in (
            {"2": {"unit": 2}},
            {"3": {"weight": 200}},
            {"2": {"country": "CA"}},
            {"4": {}},
            {"3": {"unit": 3}},
        ):
            self.preview(400, rows=rows)
        self.adopt(proof, 409, version=1)
        self.adopt(proof, 409, job_version=999)
        self.adopt(proof, 409, source="future")
        self.adopt(proof, 409, rows={"3": {"unit": 1}})
        self.adopt(proof, 409, evidence="Change evidence")
        self.assertFalse(CargoLine.objects.exists())
        key = str(uuid4())
        for _ in range(2):
            out = self.call(
                "post",
                self.path + "/adopt",
                dict(self.draft, digest=proof["digest"]),
                200,
                2,
                HTTP_IDEMPOTENCY_KEY=key,
            )
            self.assertEqual(len(out["created"]), 2)
        current = self.call("get", self.key)
        self.assertEqual(current["stage"], "draft")
        self.assertEqual(current["version"], job["version"] + 1)
        self.assertEqual(current["cargo_summary"]["packages"], 5)
        self.assertEqual(current["cargo_summary"]["weight"], "100.000")
        a, b = current["cargo_lines"]
        self.assertEqual((a["net"], a["planned_unit"], a["marks"]), ("45.000", 1, "A"))
        self.assertEqual((b["net"], b["planned_unit"], b["marks"]), ("29.000", 2, "B"))
        self.assertEqual((b["origin_document"], b["origin_row"]), (self.doc["id"], 3))
        self.assertIn(self.doc["number"], b["notes"])
        self.assertEqual(
            Audit.objects.get(action="adopt_packing").changes["changes"], proof["changes"]
        )
        info = self.call("get", self.path + "/packing")
        self.assertIn("existing", info["transfer"]["blocked"])
        self.adopt(proof, 400, job_version=current["version"])
        entry = f"cargo/{b['id']}"
        self.call("patch", entry, dict(net="41"), 400, 1)
        self.call("patch", entry, dict(weight="14"), 400, 1)
        self.call("patch", entry, dict(planned_unit=3), 400, 1)
        self.call("patch", self.key, dict(quantity=1), 400, current["version"])
        edited = self.call(
            "patch", entry, dict(net="25", origin_document=None, origin_row=99), 200, 1
        )
        self.assertEqual(edited["origin_document"], self.doc["id"])
        self.assertEqual(edited["origin_row"], 3)
        self.assertEqual(edited["net"], "25.000")

    def test_roles_rollback_and_mismatched_goods(self):
        from unittest.mock import patch

        from rest_framework.exceptions import ValidationError

        self.form(CSV)
        self.confirm()
        proof = self.preview()
        self.use(self.member("sales"), self.workspace)
        self.preview(403)
        self.adopt(proof, 403)
        self.use(self.member("ops"), self.workspace)
        self.adopt(proof, 409)
        proof = self.preview()
        with patch("ops.loadsheet.transfer.on_job", side_effect=ValidationError("late failure")):
            self.adopt(proof, 400)
        self.assertFalse(CargoLine.objects.exists())
        self.assertFalse(Audit.objects.filter(resource="cargoline").exists())
        self.assertEqual(Shipment.objects.get().version, self.draft["job_version"])
        self.adopt(proof)
        self.assertEqual(CargoLine.objects.count(), 2)
        self.use(self.owner, self.remote)
        self.preview(404)
        self.use(self.owner, self.workspace)
        self.form(CSV, weight="99")
        self.confirm()
        self.preview(400)
        status = self.call("get", self.path + "/packing")["transfer"]
        self.assertEqual(status["differences"], ["weight"])
        self.form(CSV, kind="invoice")
        self.confirm()
        self.preview(400)
        self.form(CSV)
        self.review.update(
            fields=dict(self.doc["fields"], weight="99"), note="Weight corrected in letter"
        )
        self.confirm()
        self.preview(400)
        self.assertEqual(self.call("get", self.path + "/packing")["transfer"]["checks"], ["weight"])

    def test_clearance_and_stage_change(self):
        self.form(CSV, category="valuable")
        self.confirm()
        self.preview(400)
        self.draft["clearance"] = "Reviewed by handling lead"
        proof = self.preview()
        self.adopt(proof)
        self.assertEqual(CargoLine.objects.filter(clearance_ref=self.draft["clearance"]).count(), 2)
        job = self.form(CSV)
        self.confirm()
        proof = self.preview()
        Shipment.objects.filter(pk=job["id"]).update(stage="departed")
        self.adopt(proof, 400)
        self.assertFalse(CargoLine.objects.filter(shipment_id=job["id"]).exists())

    def test_original_and_review_stale_and_optional_data_cannot_supply_missing_totals(self):
        self.form(CSV)
        self.confirm()
        proof = self.preview()
        self.call("post", self.path + "/archive", dict(reason="Replacement"), 200, 2)
        self.adopt(proof, 409)
        self.adopt(proof, 400, version=3)
        self.form(CSV)
        self.confirm()
        proof = self.preview()
        Document.objects.filter(pk=self.doc["id"]).update(data=b"stale")
        self.adopt(proof, 409)
        self.form("Goods,Packages,Gross weight (kg)\nCoat,3,60\nSocks,2,40")
        self.confirm()
        self.preview(400)
        self.assertIn("incomplete", self.call("get", self.path + "/packing")["transfer"]["blocked"])
        self.assertFalse(CargoLine.objects.exists())

    def test_maximum_table_has_bounded_database_work(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        rows = "\n".join(f"SKU-{i:03},1,400,.003,CN,Box,1" for i in range(250))
        self.form("Goods,Packages,Gross weight g,CBM,COO,Package type,Unit\n" + rows, packages=250)
        self.confirm()
        proof = self.preview()
        with CaptureQueriesContext(connection) as queries:
            self.adopt(proof)
        self.assertLess(len(queries), 100)
        self.assertEqual(CargoLine.objects.count(), 250)
        self.assertEqual(Audit.objects.filter(resource="cargoline", action="create").count(), 250)

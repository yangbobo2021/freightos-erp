# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exercise file handling through the staff API and forwarding records."""

from io import BytesIO

from openpyxl import Workbook

from ops.models import Attachment, Audit, CargoLine, Document, Quote, Shipment
from ops.portal.packing import COLUMNS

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
        self.assertEqual(self.call("get", f"documents/{doc.pk}/packing"), proof)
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
        item = self.send_grid(excel(rows), "list.xlsx", body="2 lots")
        _, proof = self.mail_details(item)
        self.assertTrue(proof["usable"], proof["problems"])
        self.assertEqual(proof["sheet"], "Ship 1")
        self.assertEqual(proof["header"], 2)
        self.assertEqual(proof["total_row"], 6)
        self.assertEqual(proof["reported_raw"]["weight"], "5")
        self.assertEqual(
            proof["totals"], dict(packages=5, weight="2.268", net="1.657", volume="0.142")
        )
        self.assertEqual(proof["lines"][1]["values"]["width_cm"], "30.48")
        self.assertEqual([row["row"] for row in proof["lines"]], [3, 5])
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

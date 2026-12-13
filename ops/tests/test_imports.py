# SPDX-FileCopyrightText: 2026 yangbobo2021
import io
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import load_workbook

from ops.models import Audit, Customer, Rate

from .base import BusinessCase


class ImportTests(BusinessCase):
    def sheet(self, blob, *, kind="customers", file="data.csv", ticket=None, status=200, key=None):
        data = {"file": SimpleUploadedFile(file, blob), "kind": kind}
        if ticket is not None:
            data["ticket"] = ticket
        path = "/api/imports/preview/" if ticket is None else "/api/imports/"
        response = self.client.post(
            path, data, format="multipart", HTTP_IDEMPOTENCY_KEY=key or str(uuid4())
        )
        self.assertEqual(response.status_code, status, response.data)
        return response.json()

    def test_language_changes_only_preview_issues_and_keeps_row_identity(self):
        source = "name,email\n海岸,team@example.org\n海岸,sale@example.org\nOcean,wrong".encode()
        zh = self.sheet(source)
        self.client.credentials(HTTP_X_WORKSPACE=str(self.workspace.pk), HTTP_ACCEPT_LANGUAGE="en")
        en = self.sheet(source)
        self.assertEqual(en["sample"], zh["sample"])
        self.assertEqual(en["sample"][0]["values"]["name"], "海岸")
        for result in (en, zh):
            self.assertEqual(result["count"], 3)
            self.assertEqual(result["invalid"], 2)
            self.assertEqual([r["row"] for r in result["errors"]], [3, 4])
            self.assertFalse(result["ticket"])
        self.assertNotRegex(str(en["errors"]), "[一-龟]")
        self.assertIn("duplicate", en["errors"][0]["message"].lower())
        self.assertIn("email", en["errors"][1]["message"])
        self.assertIn("电子邮箱", zh["errors"][1]["message"])
        invalid = self.sheet(b"name\nABC,DEF", status=400)
        self.assertIn("Row 2", str(invalid))
        self.assertFalse(Customer.objects.exists())

    def test_template_and_atomic_customer_sheet(self):
        template = self.client.get("/api/imports/", {"kind": "customers"})
        self.assertEqual(template.status_code, 200)
        book = load_workbook(io.BytesIO(template.content))
        self.assertEqual(book.active["A1"].value, "名称")
        book.active.append(
            ["远东代理", "吴", "team@example.org", "+86 020", "上海", 12, "新客户", True]
        )
        book.active.append(["华东代理", "周", "team2@example.org", "021", "宁波", 21, "", False])
        stream = io.BytesIO()
        book.save(stream)
        payload = stream.getvalue()
        check = self.sheet(payload, file="客户.xlsx")
        self.assertEqual(check["invalid"], 0)
        self.assertEqual(check["unverified_phones"], [2, 3])
        self.assertFalse(Customer.objects.exists())
        self.sheet(b"name\na\nb\n", ticket=check["ticket"], status=400)
        self.use(self.owner, self.remote)
        self.sheet(payload, file="客户.xlsx", ticket=check["ticket"], status=400)
        self.use(self.owner, self.workspace)
        key = str(uuid4())
        for _ in range(2):
            done = self.sheet(
                payload, file="客户.xlsx", ticket=check["ticket"], status=201, key=key
            )
        self.assertEqual(done["created"], 2)
        self.assertEqual(Customer.objects.count(), 2)
        self.assertFalse(Customer.objects.get(name="华东代理").active)
        self.assertEqual(
            Audit.objects.filter(action="import", changes__batch=done["batch"]).count(), 2
        )
        self.assertEqual(self.sheet(payload, file="客户.xlsx")["invalid"], 2)
        self.assertEqual(self.create("customers", {"name": "next"})["number"][-5:], "00003")

    def test_recheck_duplicate_prevents_partial_write(self):
        invalid = self.sheet(b"name,email\na,a@example.org\nA,b@example.org\nc,invalid")
        self.assertEqual(invalid["invalid"], 2)
        self.assertFalse(invalid["ticket"])
        payload = b"name\nA\nB\nC"
        valid = self.sheet(payload)
        self.create("customers", {"name": "b"})
        self.sheet(payload, ticket=valid["ticket"], status=400)
        self.assertEqual(list(Customer.objects.values_list("name", flat=True)), ["b"])
        self.sheet(b"A,B\n1,2", status=400)
        self.sheet(b"name\n" + b"A\n" * 1001, status=400)

    def test_rate_rows_permissions_and_date_validation(self):
        content = "起运港,目的港,承运人,箱型,币种,买价,卖价,生效日期,有效期至,航程天数\nCNSHA,NLRTM,Travel,40HQ,USD,1078.99,1290.33,2026-01-01,2027-01-01,29\n".encode(
            "utf-8-sig"
        )
        self.use(self.member("ops"), self.workspace)
        self.sheet(content, kind="rates", status=403)
        self.use(self.member("sales"), self.workspace)
        invalid = self.sheet(content.replace(b"2027", b"2025"), kind="rates")
        self.assertEqual(invalid["errors"][0]["row"], 2)
        valid = self.sheet(content, kind="rates")
        self.sheet(content, kind="rates", ticket=valid["ticket"], status=201)
        self.assertEqual(Rate.objects.get().carrier, "Travel")
        self.assertEqual(self.sheet(content, kind="rates")["invalid"], 1)

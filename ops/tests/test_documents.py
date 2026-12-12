# SPDX-FileCopyrightText: 2026 yangbobo2021
import io
from email.message import EmailMessage
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from openpyxl import Workbook

from ops.models import Document

from .base import BusinessCase


class DocumentTests(BusinessCase):
    def setUp(self):
        super().setUp()
        self.customer = self.create("customers", {"name": "海星"})
        self.lane = {
            "origin": "CNSHA",
            "destination": "DEHAM",
            "equipment": "40HQ",
            "quantity": 2,
            "customer": self.customer["id"],
        }

    def test_email_to_quote_to_job(self):
        book = Workbook()
        book.active.append(["Packages", 1280])
        book.active.append(["Gross Weight", "12000 kg"])
        buf = io.BytesIO()
        book.save(buf)
        mail = EmailMessage()
        mail["From"] = "Johnny <john@example.com>"
        mail["Subject"] = "询价 | 上海 → 汉堡"
        mail.set_content("上海到汉堡，2×40HQ\n品名：家具\n货好时间：2027年12月18日")
        mail.add_attachment(
            buf.getvalue(), maintype="application", subtype="octet-stream", filename="packing.xlsx"
        )
        key = str(uuid4())
        for _ in range(2):
            eml = SimpleUploadedFile("order.eml", mail.as_bytes())
            result = self.client.post(
                "/api/inbox/", {"file": eml}, format="multipart", HTTP_IDEMPOTENCY_KEY=key
            )
            self.assertEqual(result.status_code, 201, result.data)
        item = result.json()
        self.assertEqual(
            item["fields"],
            {
                "origin": "CNSHA",
                "destination": "DEHAM",
                "equipment": "40HQ",
                "quantity": "2",
                "goods": "家具",
                "ready_on": "2027-12-18",
                "packages": "1280",
                "weight": "12000",
            },
        )
        quote = self.create(
            "quotes",
            dict(
                self.lane,
                enquiry=item["id"],
                buy=2000,
                sell=2200,
                currency="USD",
                carrier="OW",
                valid_until=str(timezone.localdate()),
            ),
        )
        url = f"quotes/{quote['id']}"
        self.call("post", url + "/review", {"decision": "approved"}, 200, 1)
        job = self.create(url + "/accept", {"evidence": "Approved by email"}, version=2)
        document = Document.objects.get()
        self.assertEqual(document.shipment_id, job["id"])
        self.assertEqual(document.kind, "packing")
        self.assertEqual(document.fields["packages"], "1280")
        downloaded = self.client.get(f"/api/documents/{document.pk}/original/")
        self.assertEqual(b"".join(downloaded.streaming_content), buf.getvalue())
        self.use(self.owner, self.remote)
        self.assertEqual(
            self.client.get(f"/api/documents/{document.pk}/original/").status_code, 404
        )

    def test_document_conflict_resolution_and_archives(self):
        job = self.create("shipments", dict(self.lane, packages=1280, weight="987.23"))
        data = {
            "shipment": job["id"],
            "kind": "hbl",
            "text": "Packages: 1208 CTNS\n毛重：987.23 kg",
        }
        doc = self.create("documents", data)
        self.call("post", "documents", data, 409)
        shipment = f"shipments/{job['id']}"
        issues = self.call("get", shipment)["discrepancies"]
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["values"][1], {"source": doc["number"], "value": "1208"})
        endpoint = f"documents/{doc['id']}"
        self.call("post", endpoint + "/review", {"fields": {"packages": "-2"}}, 400, 1)
        self.call(
            "post",
            endpoint + "/review",
            {"fields": {"packages": "1,280"}, "note": "Verified"},
            200,
            1,
        )
        self.assertEqual(self.call("get", shipment)["discrepancies"], [])
        self.assertEqual(self.call("get", endpoint)["text"], data["text"])
        self.call("post", endpoint + "/archive", {"reason": "Corrected version arrived"}, 200, 2)
        self.assertEqual(self.client.get("/api/documents/?state=archived").json()["count"], 1)
        self.assertEqual(self.client.get("/api/documents/?state=pending").json()["count"], 0)

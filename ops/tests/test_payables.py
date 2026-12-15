# SPDX-FileCopyrightText: 2026 yangbobo2021
import io
import json
from datetime import timedelta
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from openpyxl import Workbook

from ops.billing.models import FreightBill
from ops.models import Audit, Charge
from ops.payables.models import SupplierLink, SupplierPacket

from .test_billing import BillCase


class SourceCase(BillCase):
    def source(self, ref="F9001", job=None, item="Delivery fee", total="165.78", vendor=None):
        return "\n".join(
            [
                f"供应商：{vendor or self.party}",
                f"Invoice No: {ref}",
                f"开票日期：{self.today}",
                f"Due date: {self.today + timedelta(days=15)}",
                "Currency: USD",
                f"{job or self.jobs[0]['number']} | {item} | {total} | 0",
                f"Grand total: USD {total}",
            ]
        )

    def upload(self, filename, data, status=201):
        result = self.client.post(
            "/api/payables/", {"file": SimpleUploadedFile(filename, data)}, format="multipart"
        )
        self.assertEqual(result.status_code, status, result.data)
        return result.json()

    def ingest(self, **kw):
        return self.create("payables", dict(text=self.source(**kw)))

    def act_source(self, p, op, status=200, **kw):
        return self.call("post", f"payables/{p['id']}/{op}", kw, status, p["version"])

    def match(self, p, **kw):
        return self.act_source(p, "match", document=dict(p["extracted"], **kw))

    def submit(self, p, match, choices, status=200):
        return self.act_source(
            p,
            "submit",
            status,
            document=match["document"],
            snapshot=match["snapshot"],
            choices=choices,
            evidence="Verified printed total",
        )


class SupplierBills(SourceCase):
    def test_parse_match_cost_variance_and_record_after_independent_review(self):
        line = self.charge(direction="AP", item="Delivery")
        self.charge(direction="AP", index=1, item="Delivery", amount="161.20")
        self.charge()
        p = self.ingest(total="161.20")
        self.assertEqual(p["warnings"], [])
        self.assertEqual(p["count"], 1)
        self.assertEqual(p["extracted"]["lines"][0]["source"], 6)
        proposal = self.match(p)
        first = proposal["rows"][0]
        self.assertEqual(first["reason"], "variance")
        self.assertEqual(first["proposed"], line["charge"])
        self.assertEqual(first["options"][0]["variance"], "-4.58")
        self.assertIn("job", first["options"][0]["factors"])
        self.submit(p, proposal, [line], 400)
        result = self.submit(p, proposal, [dict(line, reason="Agreed discount")])
        self.assertEqual(Charge.objects.get(pk=line["charge"]).state, "estimated")
        self.submit(p, proposal, [line], 409)
        pending = self.call("get", "bills/" + str(result["id"]))
        self.assertEqual(pending["source"], p["id"])
        self.assertEqual(pending["direction"], "AP")
        self.assertEqual(pending["state"], "review")
        self.act(pending, "approve", 403)
        self.use(self.peer, self.workspace)
        bill = self.act(pending, "approve")
        self.assertEqual(bill["amount"], "161.20")
        self.assertTrue(SupplierLink.objects.get().assignments[0]["accepted"])
        job = self.call("get", f"shipments/{self.jobs[0]['id']}")
        self.assertEqual(job["totals"]["USD"]["ap"], "161.20")
        self.assertEqual(self.call("get", "payables", dict(q="F900", state="linked"))["count"], 1)

    def test_tabular_multirow_conflicts_duplicates_and_merged_allocation(self):
        one = self.charge(direction="AP", item="Transport")
        key = self.jobs[0]["number"]
        raw = "供应商,发票号,开票日期,到期日,币种,总计,单票号,费用项,金额,税额\n"
        raw += f"{self.party},V1,{self.today},{self.today},USD,160.00,{key},Transport,110,10\n"
        raw += f"{self.party},V1,{self.today},{self.today},USD,160.00,{key},Transport,50,2\n"
        p = self.upload("成本.csv", raw.encode())
        self.assertEqual(p["warnings"], [])
        self.assertEqual(p["extracted"]["calculated"], "160.00")
        self.upload("another.csv", raw.encode(), 409)
        self.assertEqual(SupplierPacket.objects.count(), 1)
        download = self.client.get(f"/api/payables/{p['id']}/original/")
        self.assertEqual(b"".join(download.streaming_content), raw.encode())
        self.act_source(p, "match", 400, document=dict(p["extracted"], total="159.99"))
        match = self.match(p)
        self.assertTrue(
            all(row["proposed"] is None and row["reason"] == "collision" for row in match["rows"])
        )
        self.submit(p, match, [one, one], 400)
        choice = dict(one, reason="Combined transport fee")
        result = self.submit(p, match, [choice, choice])
        bill = self.call("get", "bills/" + str(result["id"]))
        self.assertEqual((bill["items"], bill["amount"], bill["tax"]), (1, "160.00", "12.00"))
        self.assertEqual(len(SupplierLink.objects.get().assignments), 2)

    def test_xlsx_flags_a_mismatched_total_requires_checked_version_and_preserves_returned_source(
        self,
    ):
        w = Workbook()
        sheet = w.active
        sheet.append(["Vendor", self.party])
        sheet.append(["Invoice number", "AP440"])
        sheet.append(["Invoice date", self.today])
        sheet.append(["Due", self.today])
        sheet.append(["Grand Total", "USD 150.00"])
        sheet.append(["Ref", "Charge", "Gross", "VAT"])
        sheet.append([self.jobs[0]["number"], "Delivery", 145, 10])
        blob = io.BytesIO()
        w.save(blob)
        p = self.upload("billing.xlsx", blob.getvalue())
        self.assertIn("total", p["warnings"])
        self.act_source(p, "match", 400, document=p["extracted"])
        line = self.charge(direction="AP", item="Delivery", amount="145")
        match = self.match(p, total="145")
        self.assertIn("total", match["amended"])
        Charge.objects.filter(pk=line["charge"]).update(version=2)
        self.submit(p, match, [line], 409)
        current = self.match(p, total="145")
        result = self.submit(p, current, [dict(line, version=2)])
        b = self.call("get", "bills/" + str(result["id"]))
        self.use(self.peer, self.workspace)
        returned = self.act(b, "reject", reason="New document reference")
        self.act(returned, "edit", 400)
        self.assertEqual(self.call("get", "payables", dict(state="pending"))["count"], 0)
        self.act(returned, "cancel", reason="Rematch")
        current = self.call("get", "payables/" + str(p["id"]))
        self.assertFalse(current["linked"])
        self.assertEqual(current["results"][0]["amended"], ["total"])
        self.assertEqual(self.match(current, total="145")["rows"][0]["proposed"], line["charge"])

    def test_missing_ambiguous_out_of_scope_and_learned_accounts(self):
        line = self.charge(direction="AP", item="Cartage")
        other = self.charge(direction="AP", item="Cartage")
        wrong = self.charge(direction="AP", party="Wrong Payee")
        p = self.ingest(item="Cartage")
        match = self.match(p)
        self.assertEqual(match["rows"][0]["reason"], "ambiguous")
        self.assertIsNone(match["rows"][0]["proposed"])
        self.submit(p, match, [dict(wrong, reason="Mismatch")], 400)
        result = self.submit(p, match, [dict(line, reason="PO-1")])
        p2 = self.ingest(ref="F9002", item="Cartage", job="NONE")
        fact = dict(p2["extracted"]["lines"][0], ref="")
        self.assertIsNone(self.match(p2, lines=[fact])["rows"][0]["proposed"])
        self.use(self.peer, self.workspace)
        bill = self.call("get", "bills/" + str(result["id"]))
        self.act(bill, "approve")
        learned = self.match(p2, lines=[fact])["rows"][0]
        self.assertEqual(learned["proposed"], other["charge"])
        self.assertIn("history", learned["options"][0]["factors"])
        self.use(self.owner, self.remote)
        self.call("get", f"payables/{p['id']}", status=404)
        self.call("get", f"payables/{p['id']}/original", status=404)
        remote = self.ingest(item="Cartage")
        self.assertFalse(self.match(remote)["rows"][0]["options"])
        self.use(self.member("sales"), self.workspace)
        self.call("get", "payables", status=403)
        self.call("get", f"payables/{p['id']}/original", status=403)
        self.use(self.member("auditor"), self.workspace)
        self.assertEqual(self.call("get", "payables")["count"], 2)
        self.act_source(p2, "archive", 403, reason="Skip")

    @patch("ops.vision.recognize")
    def test_scan_original_kept_and_requires_review(self, ocr):
        p = self.upload("receipt.png", b"\x89PNG\r\n\x1a\nPNG")
        self.assertIn("scan", p["warnings"])
        ocr.return_value = {"text": self.source(), "truncated": True}
        scanned = self.act_source(p, "read", method="vision")
        self.assertIn("truncated", scanned["warnings"])
        self.assertEqual(scanned["reference"], "F9001")
        self.assertEqual(scanned["checksum"], p["checksum"])
        self.act_source(p, "read", 409, method="vision")
        ocr.assert_called_once()
        self.assertFalse(FreightBill.objects.exists())

    @patch("ops.vision.engine", return_value="tesseract")
    @patch("ops.vision.invoke")
    def test_scan_keeps_page_map_into_matching_and_independent_review(self, read, _engine):
        data = b"\x89PNG\r\n\x1a\nSupplier"
        p = self.upload("invoice.png", data)
        read.return_value = dict(
            pages=1,
            scanned=1,
            lines=[
                dict(text=s, page=1, confidence=0.55 if i == 5 else 0.98)
                for i, s in enumerate(self.source().splitlines())
            ],
        )
        scanned = self.act_source(p, "read", method="vision")
        scan = scanned["extracted"]["scan"]
        self.assertEqual(scan["engine"], "tesseract")
        self.assertEqual(scan["uncertain"], [6])
        self.assertEqual(scan["positions"][5]["offset"], 6)
        self.assertEqual(scanned["reference"], "F9001")
        self.assertEqual(self.match(scanned)["document"]["total"], "165.78")
        self.assertEqual(bytes(SupplierPacket.objects.get().data), data)
        self.assertFalse(FreightBill.objects.exists())
        credit = self.act_source(scanned, "classify", reason="Supplier confirmed original type")
        self.assertEqual(credit["extracted"]["scan"], scan)

    @override_settings(OPENAI_API_KEY="test-provider")
    @patch("ops.assistant.httpx.post")
    def test_model_per_request_permission_and_schema(self, http):
        p = self.ingest()
        self.act_source(p, "read", 403, method="model", share=True)
        self.workspace.ai_enabled = True
        self.workspace.save()
        self.act_source(p, "read", 403, method="model")
        http.assert_not_called()
        result = {
            **{
                k: p["extracted"][k]
                for k in (
                    "vendor",
                    "reference",
                    "issue_on",
                    "due_on",
                    "currency",
                    "total",
                    "tax_total",
                )
            },
            "lines": [dict(ref="F1", item="Delivery", amount="165.78", tax="")],
        }
        http.return_value.json.return_value = {
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": json.dumps(result)}],
                }
            ],
        }
        value = self.act_source(p, "read", method="model", share=True)
        self.assertEqual(value["method"], "model")
        event = Audit.objects.get(action="model_request")
        self.assertEqual(
            (
                event.changes["purpose"],
                event.changes["scope"],
                event.changes["source_id"],
                event.changes["version"],
            ),
            ("supplier", "text", p["id"], p["version"]),
        )
        self.assertNotIn(str(self.party), str(event.changes))
        self.assertEqual(
            Audit.objects.get(action="model_result", target=event.pk).changes["status"], "returned"
        )
        self.assertEqual(value["extracted"]["lines"][0]["ref"], "F1")
        payload = http.call_args.kwargs["json"]
        self.assertFalse(payload["store"])
        self.assertTrue(payload["text"]["format"]["strict"])
        self.assertNotIn("estimated", json.dumps(payload["input"]))
        self.assertFalse(FreightBill.objects.exists())

# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Keep human confirmation authoritative for local, paged recognition."""

import io
import subprocess
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from PIL import Image
from rest_framework.exceptions import ValidationError

from ops import vision
from ops.adapters import scan_worker
from ops.extraction import MAIL_KEYS
from ops.models import Attachment, Audit, Document, InstanceEvent, Membership

from .base import BusinessCase
from .test_actions import Act


def line(text, page=1, confidence=0.95, **kw):
    return dict(page=page, text=text, confidence=confidence, **kw)


def packet(*rows, pages=1):
    return dict(pages=pages, scanned=min(pages, 5), lines=list(rows))


def image():
    data = io.BytesIO()
    Image.new("RGBA", (500, 170), (245, 250, 240, 120)).save(data, format="PNG")
    return data.getvalue()


class ScanWorker(SimpleTestCase):
    def test_bilingual_lines_preserve_pages_and_suppress_disagreements(self):
        first = packet(
            line("AIR FREIGHT EXPORT"),
            line("PVG to LAX"),
            line("Gross Weight: 1,234.50 KG"),
            line("Packages: 42 CTNS"),
            line("发货人：海桥贸易", 2),
            line("毛重：1400 KG", 2, 0.41),
            line("件数：42件", 2),
            line("Volume: 5 CBM", 2, clipped=True),
            pages=3,
        )
        scan = vision.decode(first, "tesseract")
        self.assertEqual(scan["blank"], [3])
        self.assertTrue(scan["truncated"])
        self.assertEqual(scan["uncertain"], [6, 8])
        result = vision.suggest(scan, MAIL_KEYS)
        self.assertEqual(
            result["fields"],
            dict(
                mode="air",
                direction="export",
                origin="CNPVG",
                destination="USLAX",
                shipper="海桥贸易",
                packages="42",
            ),
        )
        rows = result["choices"]["weight"]
        self.assertEqual(
            [(r["value"], r["page"], r["offset"], r["line"]) for r in rows],
            [("1234.50", 1, 3, 3), ("1400", 2, 2, 6)],
        )
        self.assertTrue(rows[-1]["uncertain"])
        self.assertNotIn("positions", vision.summary(scan))
        self.assertNotIn("text", vision.summary(scan, positions=True))

    def test_document_and_process_limits_do_not_turn_fragments_into_numbers(self):
        with patch.object(vision, "MAX_TEXT", 23):
            scan = vision.decode(
                packet(line("Packages: 245"), line("Weight: 25600 kg"), pages=7), "vision"
            )
        self.assertEqual(scan["text"], "Packages: 245")
        self.assertEqual(scan["scanned"], 5)
        self.assertTrue(scan["truncated"])
        for data in [
            packet(line(" ", 1)),
            packet(line("abcd", 0)),
            packet(line("A", 2), line("B", 1), pages=2),
            packet(line("ok", confidence=float("nan"))),
            packet(line(33)),
            packet(line("A", 3)),
            packet(line("ok"), pages=-4),
        ]:
            with self.assertRaises((ValueError, ValidationError)):
                vision.decode(data, "vision")
        source = SimpleNamespace(mime="image/png", data=image())
        with (
            patch.object(vision, "engine", return_value="tesseract"),
            patch.object(vision, "invoke", side_effect=subprocess.TimeoutExpired("reader", 45)),
        ):
            for _ in range(2):
                with self.assertRaises(ValidationError):
                    vision.recognize(source)

    def test_linux_pixels_tokens_and_weakest_word_are_kept_local(self):
        def read_pixels(args, data):
            self.assertEqual(args[:3], ["/usr/bin/tesseract", "stdin", "stdout"])
            self.assertIn("eng+chi_sim", args)
            self.assertTrue(data.startswith(b"P5"))
            self.assertNotIn(b"iCCP", data)
            words = [
                (1, 93.3, "发"),
                (1, 91, "货"),
                (1, 82, "人"),
                (1, 94, "海"),
                (1, 89, "桥"),
                (2, 44, "Packages:"),
                (2, 90, "24"),
            ]
            return "\n".join(
                f"5\t1\t1\t1\t{n}\t1\t10\t10\t12\t12\t{score}\t{text}" for n, score, text in words
            ).encode()

        with patch.object(scan_worker, "run", side_effect=read_pixels):
            result = scan_worker.read(image(), "image/png")
        self.assertEqual(
            result["lines"],
            [
                line("发货人海桥", confidence=0.82, clipped=False),
                line("Packages: 24", confidence=0.44, clipped=False),
            ],
        )
        with self.assertRaises(ValueError):
            scan_worker.read(b"1" * (8 * 1024 * 1024 + 1), "image/png")

    def test_linux_pdf_reads_only_five_pages_in_order(self):
        source = io.BytesIO()
        frame = Image.new("RGB", (64, 96), "white")
        frame.save(source, format="PDF", save_all=True, append_images=[frame] * 5)
        pages = []

        def command(args, data):
            if args[0] == scan_worker.RENDER:
                pages.append(int(args[args.index("-f") + 1]))
                self.assertEqual(data, source.getvalue())
                return b"P5\n1 1\n255\nX"
            return b"5\t1\t1\t1\t1\t1\t10\t10\t12\t12\t96\tPackages: 40"

        with patch.object(scan_worker, "run", side_effect=command):
            read = vision.decode(
                scan_worker.read(source.getvalue(), "application/pdf"), "tesseract"
            )
        self.assertEqual(pages, [1, 2, 3, 4, 5])
        self.assertEqual(read["pages"], 6)
        self.assertEqual([p["page"] for p in read["positions"]], pages)
        self.assertTrue(read["truncated"])


class ScanProof(Act, BusinessCase):
    def setUp(self):
        super().setUp()
        self.source = image()
        company = self.create("customers", {"name": "East"})
        job = self.create(
            "shipments",
            dict(
                origin="CNSHA",
                destination="USLAX",
                quantity=1,
                equipment="20GP",
                customer=company["id"],
            ),
        )
        result = self.client.post(
            "/api/documents/",
            dict(
                shipment=job["id"],
                kind="packing",
                file=SimpleUploadedFile("front.png", self.source),
            ),
            format="multipart",
        )
        self.assertEqual(result.status_code, 201, result.data)
        self.doc = result.json()
        self.params = dict(purpose="document", mode="vision", id=self.doc["id"])

    def read(self, status=200, rows=None, before=None):
        def result(*args):
            if before:
                before()
            return rows or packet(line("Packages: 42"), line("Gross Weight: 100 KG"))

        with (
            patch.object(vision, "engine", return_value="vision"),
            patch.object(vision, "invoke", side_effect=result),
            patch("ops.assistant.httpx.post") as provider,
        ):
            response = self.call("post", "assist", self.params, status)
            provider.assert_not_called()
            return response

    def test_review_records_actual_source_choices_and_edits_without_changing_image(self):
        preview = self.read(
            rows=packet(
                line("Packages: 42"),
                line("Packages: 52", 2),
                line("Gross Weight: 900 KG", 2),
                pages=2,
            )
        )
        self.assertEqual(preview["fields"], {"weight": "900"})
        self.assertEqual(Document.objects.get().fields, {})
        self.call(
            "post",
            f"documents/{self.doc['id']}/review",
            dict(
                proposal=preview["proposal"],
                fields=dict(packages="52", weight="850"),
                scan_confirmed=dict(packages="52"),
            ),
            version=1,
        )
        audit = Audit.objects.get(action="review", resource="document").changes["scan_decisions"]
        self.assertEqual(audit["packages"], dict(page=2, offset=1, state="accepted", line=2))
        self.assertEqual(audit["weight"]["state"], "corrected")
        self.assertEqual(bytes(Document.objects.get().data), self.source)

    def test_action_contract_accepts_confirmed_values_per_field_and_retains_both_readings(self):
        reading = self.read(rows=packet(line("Packages: 42"), line("Packages: 52", 2), pages=2))
        form = self.call("get", "actions", dict(action="documents.review", target=self.doc["id"]))
        options = {v["key"]: v["type"] for v in form["parameters"]}
        self.assertEqual((options["scans"], options["scan_confirmed"]), ("list", "json"))
        args = dict(scans=[reading["proposal"]], fields=dict(packages="52"))
        self.preview(
            "documents.review", self.doc, dict(args, scan_confirmed=["packages"]), status=400
        )
        self.preview(
            "documents.review", self.doc, dict(args, scan_confirmed=dict(packages="42")), status=400
        )
        plan = self.preview(
            "documents.review", self.doc, dict(args, scan_confirmed=dict(packages="52"))
        )
        self.assertFalse(Document.objects.get().fields)
        result = self.confirm(plan)
        self.assertEqual(result, self.confirm(plan))
        data = self.call("get", f"documents/{self.doc['id']}")["scan_review"]
        self.assertEqual(data["confirmed"], ["packages"])
        (source,) = data["sources"]
        self.assertEqual(source["decisions"]["packages"]["page"], 2)
        self.assertEqual(len(source["readings"]["packages"]), 2)

    def test_source_change_or_role_revision_rejects_late_scan(self):
        self.read(409, before=lambda: Document.objects.filter(pk=self.doc["id"]).update(version=2))
        self.read(
            403,
            before=lambda: Membership.objects.filter(
                workspace=self.workspace, user=self.owner
            ).update(version=2),
        )
        self.assertFalse(Audit.objects.filter(action="vision_extract").exists())
        self.assertEqual(Document.objects.get().fields, {})

    def test_replaced_inquiry_image_invalidates_the_proposal_during_read(self):
        mail = self.client.post(
            "/api/inbox/",
            dict(file=SimpleUploadedFile("receive.png", self.source)),
            format="multipart",
        )
        self.assertEqual(mail.status_code, 201, mail.data)
        first = mail.json()
        attachment = first["attachments"][0]["id"]
        self.params.update(purpose="inbox", id=first["id"], attachment=attachment)
        self.read(409, before=lambda: Attachment.objects.filter(pk=attachment).update(version=2))
        self.assertFalse(Audit.objects.filter(action="vision_extract").exists())

    def test_service_pause_keeps_late_reads_out_of_the_snapshot(self):
        self.read(
            503,
            before=lambda: InstanceEvent.objects.create(
                state="paused", ticket=uuid4(), evidence="move", basis={}
            ),
        )
        self.assertFalse(Audit.objects.filter(action="vision_extract").exists())

    def test_multi_attachment_conflicts_keep_every_source_and_require_final_confirmation(self):
        mail = self.client.post(
            "/api/inbox/",
            dict(
                subject="Confirm air booking",
                body="AIR EXPORT PVG to LAX",
                file=[
                    SimpleUploadedFile("one.png", self.source),
                    SimpleUploadedFile("two.png", self.source + b"2"),
                ],
            ),
            format="multipart",
        )
        self.assertEqual(mail.status_code, 201, mail.data)
        first = mail.json()
        self.params.update(id=first["id"], purpose="inbox")
        scans = []
        for doc, value in zip(first["attachments"], [10, 12], strict=True):
            self.params.update(attachment=doc["id"])
            scans.append(
                self.read(rows=packet(line(f"Packages: {value}"), line("Gross Weight: 50 KG")))[
                    "proposal"
                ]
            )
        path = f"inbox/{first['id']}"
        base = dict(scans=scans, fields=dict(packages="11", weight="50"))
        for extra in (
            {},
            {"scan_confirmed": {"packages": "12"}},
            {"scans": scans * 2},
            {"scans": "1"},
            {"scans": [*scans, 123456]},
        ):
            self.call("post", path + "/review", dict(base, **extra), 400, 1)
        self.assertFalse(self.call("get", path)["reviewed_by"])
        self.use(self.member("ops"), self.workspace)
        approved = dict(base, scan_confirmed={"packages": "11"})
        self.call("post", path + "/review", approved, 400, 1)
        self.use(self.owner, self.workspace)
        self.call("post", path + "/review", approved, version=1)
        after = self.call("get", path)["scan_review"]
        self.assertEqual(after["confirmed"], ["packages"])
        self.assertEqual(after["fields"]["packages"], "11")
        self.assertEqual([r["proposal"] for r in after["sources"]], scans)
        for r in after["sources"]:
            self.assertEqual(r["decisions"]["weight"]["state"], "accepted")
            self.assertEqual(r["decisions"]["packages"]["state"], "corrected")
        self.call("post", path + "/review", approved, 400, 2)

    def test_extracted_field_from_the_record_also_needs_reconciliation(self):
        Document.objects.filter(pk=self.doc["id"]).update(fields={"packages": "53"})
        read = self.read()
        path = f"documents/{self.doc['id']}"
        changes = dict(scans=[read["proposal"]], fields={"packages": "42"})
        self.call("post", path + "/review", changes, 400, 1)
        self.call(
            "post", path + "/review", dict(changes, scan_confirmed=dict(packages="42")), 200, 1
        )
        review = self.call("get", path)["scan_review"]
        self.assertEqual(review["confirmed"], ["packages"])
        self.assertEqual(review["sources"][0]["decisions"]["weight"]["state"], "omitted")

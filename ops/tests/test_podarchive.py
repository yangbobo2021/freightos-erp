# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Verify a corrected delivery from an office export outside the live application."""

import json
import subprocess
import sys
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TransactionTestCase, override_settings

from ops.accounts import initialize
from ops.models import Membership
from ops.notices.models import CarrierNotice

from .test_podmail import AnnotatedMail


@override_settings(OPENAI_API_KEY="contract-only")
class ProofArchive(TransactionTestCase):
    @patch("ops.assistant.model_response")
    def test_export_binds_original_ai_review_correction_event_order_and_shipment(self, model):
        # The export command needs an outer transaction of its own.
        desk = AnnotatedMail()
        desk.owner = User.objects.create_user("local_pod_admin")
        ws = desk.workspace = initialize("Forwarding", desk.owner)
        desk.setUp()
        job, order, _, doc, row = desk.annotated()
        raw = desk.get_file(desk.base + "/original")
        desk.enable()
        model.return_value = dict(items=[desk.field()])
        reading = desk.read_ai(doc)
        choice = desk.choice(
            row,
            reading=reading["id"],
            edits=dict(person="Nina Pérez"),
            reason="Checked original signature",
        )
        desk.prepare(doc, [choice])
        result = desk.confirm()
        member = Membership.objects.get(workspace=ws, user=desk.owner)
        model.assert_called_once()

        def export(file):
            output = StringIO()
            call_command(
                "handback",
                workspace=ws.pk,
                name=ws.name,
                admin=member.pk,
                evidence="Authorized exit request A17",
                output=file,
                stdout=output,
            )
            return output.getvalue().strip().split()[-1]

        with TemporaryDirectory() as folder:
            archive = Path(folder) / "office.zip"
            checksum = export(archive)
            self.assertEqual(checksum, sha256(archive.read_bytes()).hexdigest())
            reader = Path(__file__).resolve().parents[2] / "scripts" / "read_handback.py"
            check = subprocess.run(
                [sys.executable, "-I", "-S", reader, archive, "--sha256", checksum],
                cwd=folder,
                timeout=60,
                check=True,
                capture_output=True,
            )
            self.assertIn(b"Verified office", check.stdout)

            with ZipFile(archive) as z:

                def record(name, pk):
                    (found,) = [
                        x
                        for line in z.read(f"records/{name}.jsonl").splitlines()
                        if (x := json.loads(line))["id"] == pk
                    ]
                    self.assertEqual(found["workspace_id"], ws.pk)
                    return found

                posted = record("proofposting", result["postings"][0])
                source = record("carriernotice", posted["notice_id"])
                self.assertEqual(
                    (source["id"], source["mode"], source["state"]), (doc["id"], "pod", "posted")
                )
                self.assertEqual(z.read(source["data"]["path"]), raw)
                self.assertEqual(source["checksum"], sha256(raw).hexdigest())
                suggestion = record("proofreading", posted["reading_id"])
                self.assertEqual(
                    (
                        suggestion["id"],
                        suggestion["row"],
                        suggestion["author_id"],
                        suggestion["notice_id"],
                    ),
                    (reading["id"], row["key"], member.pk, source["id"]),
                )
                self.assertEqual(suggestion["checks"], reading["checks"])
                decision = posted["decision"]
                self.assertEqual(
                    (
                        posted["row"],
                        decision["original"]["person"],
                        decision["edits"],
                        decision["reason"],
                    ),
                    (row["key"], "Nina Perez", choice["edits"], choice["reason"]),
                )
                self.assertEqual(
                    decision["marks"]["person"],
                    dict(raw="Nina Perez", quote="signed by Nina Perez", section=2, line=3),
                )
                event = record("carrierevent", posted["event_id"])
                self.assertEqual(
                    (
                        event["actor_id"],
                        event["person"],
                        event["receipt"],
                        event["pieces"],
                        event["action"],
                    ),
                    (member.pk, "Nina Pérez", "P-77", 7, "receive"),
                )
                contract = record("carrierorder", event["order_id"])
                self.assertEqual(
                    (contract["id"], contract["received"], contract["shipment_id"]),
                    (order["id"], 7, job["id"]),
                )
                self.assertEqual(record("shipment", contract["shipment_id"])["stage"], "delivered")
            CarrierNotice.objects.filter(pk=doc["id"]).update(data=raw + b"altered")
            refused = Path(folder) / "bad.zip"
            with self.assertRaisesMessage(
                CommandError, "Original checksum differs in carriernotice"
            ):
                export(refused)
            self.assertFalse(refused.exists())
            self.assertEqual(sha256(archive.read_bytes()).hexdigest(), checksum)

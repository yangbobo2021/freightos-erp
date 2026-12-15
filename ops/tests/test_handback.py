# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One real client email, scoped ledger, binary originals and the offline Python reader."""

import json
import os
import subprocess
import sys
from datetime import timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from ops.accounts import initialize
from ops.continuity.archive import digest
from ops.models import Attachment, Audit, Charge, Customer, Invitation, Membership, Receipt

from .test_recovery import ArchiveCase


class Handback(ArchiveCase):
    def setUp(self):
        super().setUp()
        self.local = Membership.objects.get(workspace=self.workspace, user=self.owner)
        self.other = initialize("Overseas", User.objects.create_user("separate_operator"))
        self.admin = Membership.objects.get(workspace=self.other)
        self.archive = self.root / "customer.zip"
        for office, basis, amount in (
            (self.workspace, "Home only", "192.307"),
            (self.other, "Agency margin", "193.241"),
        ):
            buyer = Customer.objects.create(
                workspace=office, number="C1", name="Shipping Co", notes=basis
            )
            Charge.objects.create(
                workspace=office,
                service_customer=buyer,
                number="F1",
                party=buyer.name,
                direction="AR",
                item="Handling",
                amount=amount,
                currency="KWD",
            )
        self.invite = Invitation.objects.create(
            workspace=self.workspace,
            digest="d" * 64,
            role="sales",
            expires_at=timezone.now() + timedelta(days=2),
        )

    def export(self, **kw):
        result = StringIO()
        data = dict(
            workspace=self.workspace.pk,
            name=self.workspace.name,
            admin=self.local.pk,
            evidence="Verified written request 441",
            output=self.archive,
        )
        call_command("handback", stdout=result, **(data | kw))
        return result.getvalue().strip().split()[-1]

    def independent(self, *args, success=True):
        with TemporaryDirectory() as folder:
            source = Path(__file__).resolve().parents[2] / "scripts" / "read_handback.py"
            reader = Path(folder) / "inspect_export.py"
            reader.write_bytes(source.read_bytes())
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-S",
                    reader,
                    self.archive,
                    "--sha256",
                    self.sha,
                    *map(str, args),
                ],
                cwd=folder,
                capture_output=True,
                check=False,
                timeout=60,
            )
            self.assertEqual(result.returncode == 0, success, result.stderr[:300])
            return result.stdout

    def test_isolated_reader_checks_office_precision_audit_references_and_exact_files(self):
        self.sha = self.export()
        self.assertEqual(self.sha, digest(self.archive))
        self.assertEqual(self.archive.stat().st_mode & 0o777, 0o600)
        self.assertIn(b"Verified office", self.independent())
        info = Audit.objects.get(action="handback_ready")
        self.assertIsNone(info.user)
        self.assertEqual(info.changes["sha256"], self.sha)
        self.assertEqual(info.changes["files"], 4)
        charge = json.loads(self.independent("--table", "charge"))
        self.assertEqual((charge["currency"], charge["amount"]), ("KWD", "192.307"))
        with ZipFile(self.archive) as z:
            manifest = json.loads(z.read("manifest.json"))
            copies = [json.loads(row) for row in z.read("records/original.jsonl").splitlines()]
            self.assertEqual(
                {row["resource"]: z.read(row["payload"]["path"]) for row in copies},
                {"enquiry": self.email, "attachment": self.file},
            )
            fields = manifest["tables"]["charge"]["fields"]
            self.assertEqual(fields["amount"]["scale"], 3)
            self.assertEqual(fields["service_customer_id"]["references"], "customer")
            branch = json.loads(z.read("records/customer.jsonl"))
            self.assertEqual(
                (branch["id"], branch["notes"]), (charge["service_customer_id"], "Home only")
            )
            archive = b"".join(z.read(name) for name in z.namelist())
            for secret in (
                "Agency margin",
                "separate_operator",
                "193.241",
                self.invite.digest,
                str(Receipt.objects.get().key),
                self.owner.password,
            ):
                self.assertNotIn(secret.encode(), archive)
            for key in (
                "invitation",
                "clientinvite",
                "receipt",
                "clientwrite",
                "loginattempt",
                "auth_user",
                "django_session",
            ):
                self.assertNotIn(key, manifest["tables"])
            self.assertEqual(manifest["ticket"], info.changes["ticket"])
        for table, column, original in (
            ("enquiry", "original", self.email),
            ("attachment", "data", self.file),
        ):
            row = json.loads(self.independent("--table", table))
            output = self.root / table
            args = ("--table", table, "--id", row["id"], "--original", column, "--output", output)
            self.independent(*args)
            self.assertEqual(output.read_bytes(), original)
            self.independent(*args, success=False)
            self.assertEqual(output.read_bytes(), original)
        self.independent("--table", "receipt", success=False)
        self.independent("--table", "charge", "--id", 999999999, success=False)

    def test_reviewed_cutover_reproduces_source_and_links_without_login_data(self):
        from hashlib import sha256

        from ops.billing.identity import identity
        from ops.models import Shipment
        from ops.opening.models import OpeningBatch, OpeningClaim, OpeningOrigin

        raw = b"external,customer,mode\nA12,C1,air\n"
        today = timezone.localdate()
        batch = OpeningBatch.objects.create(
            workspace=self.workspace,
            number="OB1",
            kind="shipments",
            system="Previous",
            cutoff=today,
            evidence="Cutover control",
            source_name="legacy.csv",
            data=raw,
            checksum=sha256(raw).hexdigest(),
            digest="f" * 64,
            summary={"jobs": 1},
            controls={"jobs": "1"},
            rows=[{"external": "A12", "row": 2}],
            state="approved",
            preparer=self.local,
            reviewer=Membership.objects.create(
                workspace=self.workspace,
                user=User.objects.create_user("second_review"),
                role="manager",
            ),
        )
        claim = identity("job", batch.system, "A12")
        OpeningClaim.objects.create(
            workspace=self.workspace,
            batch=batch,
            sheet="jobs",
            row=2,
            kind="job",
            reference_digest=claim,
        )
        buyer = Customer.objects.get(workspace=self.workspace)
        job = Shipment.objects.create(
            workspace=self.workspace,
            number="S1",
            customer=buyer,
            customer_name=buyer.name,
            mode="air",
            origin="PVG",
            destination="LAX",
            quantity=1,
        )
        OpeningOrigin.objects.create(
            workspace=self.workspace,
            batch=batch,
            row=2,
            external="A12",
            opened_on=today,
            shipment=job,
        )
        self.sha = self.export()
        line = json.loads(self.independent("--table", "openingorigin"))
        ref = json.loads(self.independent("--table", "openingclaim"))
        self.assertEqual(
            (line["shipment_id"], line["batch_id"], line["row"]), (job.pk, batch.pk, 2)
        )
        self.assertEqual(
            (ref["reference_digest"], ref["batch_id"], ref["row"]), (claim, batch.pk, 2)
        )
        output = self.root / "recovered.csv"
        self.independent(
            "--table", "openingbatch", "--id", batch.pk, "--original", "data", "--output", output
        )
        self.assertEqual(output.read_bytes(), raw)
        batch.data = b"changed"
        batch.save()
        with self.assertRaisesMessage(CommandError, "checksum"):
            self.export(output=self.root / "altered.zip")

    def test_invalid_approval_and_damaged_original_prevent_publication(self):
        junior = Membership.objects.create(
            workspace=self.workspace, user=User.objects.create_user("junior"), role="ops"
        )
        for data in (
            dict(name=self.other.name),
            dict(admin=self.admin.pk),
            dict(admin=junior.pk),
            dict(evidence="  "),
        ):
            with self.assertRaises(CommandError):
                self.export(**data)
        self.local.active = False
        self.local.save()
        with self.assertRaises(CommandError):
            self.export()
        self.local.active = True
        self.local.save()
        Attachment.objects.update(data=b"wrong original bytes")
        with self.assertRaisesMessage(CommandError, "checksum"):
            self.export()
        self.assertFalse(self.archive.exists())
        self.assertFalse(Audit.objects.filter(action__startswith="handback").exists())
        self.assertEqual(list(self.root.glob(".office-*")), [])

    def test_existing_file_is_never_replaced_even_if_created_during_export(self):
        self.archive.write_bytes(b"Existing office return")
        with self.assertRaises(CommandError):
            self.export()
        self.assertEqual(self.archive.read_bytes(), b"Existing office return")
        self.archive.unlink()
        create = os.link

        def race(source, target):
            target.write_bytes(b"Concurrent return")
            return create(source, target)

        with (
            patch("ops.continuity.handback.os.link", side_effect=race),
            self.assertRaises(CommandError),
        ):
            self.export()
        self.assertEqual(self.archive.read_bytes(), b"Concurrent return")
        self.assertTrue(Audit.objects.filter(action="handback_failed").exists())

    def test_offline_verifier_rejects_changed_missing_and_unlisted_files(self):
        self.sha = self.export()
        source = self.root / "intact.zip"
        self.archive.rename(source)
        with ZipFile(source) as archive:
            content = {name: archive.read(name) for name in archive.namelist()}
        key = next(name for name in content if name.startswith("originals/attachment/"))
        for replacement in (
            {key: b"Changed"},
            {key: None},
            {"other/file.txt": b"Unexpected"},
            {"records/charge.jsonl": b""},
        ):
            with ZipFile(self.archive, "w") as broken:
                for name, value in (content | replacement).items():
                    if value is not None:
                        broken.writestr(name, value)
            self.sha = digest(source)
            self.independent(success=False)
            self.sha = digest(self.archive)
            self.independent(success=False)

    def test_unresolved_client_link_blocks_mixed_office_export(self):
        # Preserve the foreign office's row, including when a source import was inconsistent.
        foreign = Customer.objects.get(workspace=self.other)
        Charge.objects.filter(workspace=self.workspace).update(service_customer=foreign)
        with self.assertRaisesMessage(CommandError, "foreign record reference"):
            self.export()
        self.assertFalse(self.archive.exists())
        self.assertTrue(Customer.objects.filter(pk=foreign.pk, workspace=self.other).exists())
        self.assertFalse(Audit.objects.filter(action="handback_ready").exists())

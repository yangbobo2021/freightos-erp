# SPDX-FileCopyrightText: 2026 yangbobo2021
import hashlib
import json
import os
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from email.message import EmailMessage
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import psycopg
from django.conf import settings
from django.contrib.auth.models import Group, Permission, User
from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TransactionTestCase
from django.utils import timezone
from psycopg import sql
from rest_framework.test import APIClient

from ops.accounts import initialize
from ops.continuity import archive
from ops.continuity.proof import encode, inventory
from ops.rfq.models import BidDocument, SupplierBid


class ArchiveCase(TransactionTestCase):
    """Use full Django business tables in both database engines."""

    def setUp(self):
        self.owner = User.objects.create_user("archive_owner")
        self.workspace = initialize("Forwarder", self.owner)
        role = Group.objects.create(name="Verification")
        permission = Permission.objects.create(
            content_type=ContentType.objects.get_for_model(User),
            codename="exercise_account",
            name="Exercise a restored account",
        )
        role.permissions.add(permission)
        self.owner.groups.add(role)
        self.file = b"Goods: samples\nPackages: 5"
        self.mail, self.email = self.submit_mail(
            self.owner,
            self.workspace,
            "Pre-alert to Hamburg",
            "Shanghai to Hamburg, 2 x 40HQ",
            self.file,
        )
        parent = tempfile.TemporaryDirectory()
        self.addCleanup(parent.cleanup)
        self.root = Path(parent.name)
        self.filepath = self.root / "archive"
        self.pg = connection.vendor == "postgresql"
        if self.pg:
            self.assertTrue(str(connection.settings_dict["NAME"]).startswith("test_"))
        else:
            # A shared memory test DB cannot be opened by the backup process.
            with closing(sqlite3.connect(self.root / "source")) as copy:
                connection.connection.backup(copy)
            config = dict(connection.settings_dict, NAME=str(self.root / "source"))
            use = patch.dict(settings.DATABASES, default=config)
            use.start()
            self.addCleanup(use.stop)

    def submit_mail(self, user, workspace, subject, body, attachment):
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = "orders@example.org"
        message.set_content(body)
        message.add_attachment(
            attachment, maintype="application", subtype="octet-stream", filename="notes.txt"
        )
        raw = message.as_bytes()
        client = APIClient()
        client.force_login(user)
        added = client.post(
            "/api/inbox/",
            {"file": SimpleUploadedFile("request.eml", raw)},
            format="multipart",
            HTTP_X_WORKSPACE=str(workspace.pk),
            HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(added.status_code, 201, added.data)
        return added.json(), raw

    @contextmanager
    def open_db(self, target=None):
        if self.pg:
            params = connection.get_connection_params()
            if target:
                params["dbname"] = target
            with psycopg.connect(**params) as database:
                yield database
        else:
            with closing(sqlite3.connect(target or self.root / "source")) as database, database:
                yield database

    def destination(self):
        return "test_portfold_" + uuid4().hex if self.pg else str(self.root / uuid4().hex)

    def restored(self, name):
        # Called only after this test successfully created the new disposable database.
        if self.pg:
            self.assertRegex(name, r"^test_portfold_[0-9a-f]{32}$")

            def clean():
                with psycopg.connect(
                    **connection.get_connection_params(), autocommit=True
                ) as admin:
                    admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))

            self.addCleanup(clean)

    def command(self, *args):
        output = StringIO()
        call_command("snapshot", *map(str, args), stdout=output)
        return output.getvalue()

    def assert_originals(self, target):
        with self.open_db(target) as db:
            row = db.execute("SELECT subject,original FROM ops_enquiry").fetchone()
            self.assertEqual((row[0], bytes(row[1])), ("Pre-alert to Hamburg", self.email))
            self.assertEqual(
                bytes(db.execute("SELECT data FROM ops_attachment").fetchone()[0]), self.file
            )
            copies = db.execute("SELECT resource,payload FROM ops_original").fetchall()
            self.assertEqual(
                {kind: bytes(raw) for kind, raw in copies},
                {"enquiry": self.email, "attachment": self.file},
            )
            for table in ("ops_audit", "ops_receipt"):
                self.assertGreater(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM django_session").fetchone()[0], 0)


class Backup(ArchiveCase):
    def test_concurrent_copy_includes_originals_but_not_an_update_committed_during_capture(self):
        entry = "pg_run" if self.pg else "sqlite_proof"
        original = getattr(archive, entry)
        writes = []

        def concurrent(*args, **kwargs):
            if not writes:
                with self.open_db() as db:
                    db.execute("UPDATE ops_enquiry SET subject='New subject'")
                writes.append(True)
            return original(*args, **kwargs)

        with patch.object(archive, entry, concurrent):
            self.command("backup", "--output", self.filepath)
        self.assertTrue(writes)
        verified = self.command("verify", self.filepath)
        self.assertIn("archive", verified)
        if self.pg:
            self.assertIn("Restore to compare", verified)
        meta = archive.verify(self.filepath)
        proof = meta["inventory"]
        self.assertEqual(proof["files"], 4)
        self.assertEqual(proof["checked"], 4)
        self.assertNotIn("Pre-alert", str(proof))
        target = self.destination()
        result = self.command("restore", self.filepath, "--to", target)
        self.restored(target)
        self.assertIn(proof["sha256"], result)
        self.assert_originals(target)
        with self.open_db() as db:
            self.assertEqual(
                db.execute("SELECT subject FROM ops_enquiry").fetchone()[0], "New subject"
            )
            self.assertGreater(db.execute("SELECT count(*) FROM django_session").fetchone()[0], 0)

    def test_cross_region_restore_keeps_user_permissions_and_timestamps(self):
        operator = User.objects.create_user("branch_owner")
        branch = initialize("Air office", operator)
        second = Group.objects.create(name="Control")
        second.permissions.add(
            Permission.objects.create(
                content_type=ContentType.objects.get_for_model(User),
                codename="verify_branch",
                name="Reconcile branch",
            )
        )
        operator.groups.add(second)
        part = b"Goods: catalogues\nPackages: 19"
        letter, raw = self.submit_mail(
            operator, branch, "Air import to Frankfurt", "PVG to FRA, 19 cartons", part
        )
        if not self.pg:
            with closing(sqlite3.connect(self.root / "source")) as copy:
                connection.connection.backup(copy)

        def facts(db):
            # A Django connection's timestamp loader expects its configured zone.
            # Compare server epochs independently before reading rows in one zone.
            clocks = {}
            if self.pg:
                for name in ("ops_enquiry", "ops_attachment", "ops_audit", "ops_receipt"):
                    clocks[name + "_epochs"] = db.execute(
                        f"SELECT id, extract(epoch FROM created_at) FROM {name} ORDER BY id"
                    ).fetchall()
                db.execute("SET LOCAL TIME ZONE 'UTC'")
            documents = db.execute("""
                SELECT e.id, e.workspace_id, e.subject, e.original, a.workspace_id, a.data
                FROM ops_enquiry e JOIN ops_attachment a ON e.id=a.enquiry_id
                ORDER BY e.id, a.id
            """).fetchall()
            self.assertEqual(
                documents,
                [
                    (
                        self.mail["id"],
                        self.workspace.pk,
                        "Pre-alert to Hamburg",
                        self.email,
                        self.workspace.pk,
                        self.file,
                    ),
                    (letter["id"], branch.pk, "Air import to Frankfurt", raw, branch.pk, part),
                ],
            )
            grants = db.execute("""
                SELECT u.username, m.workspace_id, g.name, p.codename
                FROM auth_user u JOIN ops_membership m ON m.user_id=u.id
                JOIN auth_user_groups ug ON ug.user_id=u.id
                JOIN auth_group g ON g.id=ug.group_id
                JOIN auth_group_permissions gp ON gp.group_id=g.id
                JOIN auth_permission p ON p.id=gp.permission_id
            """).fetchall()
            self.assertCountEqual(
                grants,
                [
                    ("archive_owner", self.workspace.pk, "Verification", "exercise_account"),
                    ("branch_owner", branch.pk, "Control", "verify_branch"),
                ],
            )
            return clocks | {
                name: db.execute(f"SELECT * FROM {name} ORDER BY id").fetchall()
                for name in (
                    "ops_enquiry",
                    "ops_attachment",
                    "ops_audit",
                    "ops_receipt",
                    "ops_membership",
                    "auth_user_groups",
                    "auth_group_permissions",
                    "auth_user_user_permissions",
                )
            }

        with self.open_db() as source:
            expected = facts(source)
            self.assertEqual(len(expected["ops_receipt"]), 2)
            self.assertGreaterEqual(len(expected["ops_audit"]), 4)
            self.assertGreater(
                source.execute("SELECT COUNT(*) FROM django_session").fetchone()[0], 0
            )

        with patch.dict(os.environ, PGTZ="Asia/Shanghai"):
            path = archive.backup(self.filepath)
            content = archive.verify(path)["inventory"]
            self.assertEqual(content["format"], 2)
            for name in (
                "auth_group",
                "auth_group_permissions",
                "auth_user_groups",
                "auth_permission",
                "django_content_type",
            ):
                self.assertGreater(content["tables"][name]["rows"], 0)
        with patch.dict(os.environ, PGTZ="America/Los_Angeles"):
            target = self.destination()
            result = self.command("restore", path, "--to", target)
            self.restored(target)
            self.assertIn(content["sha256"], result)
            with self.open_db(target) as db:
                restored = facts(db)
                self.assertEqual(set(restored), set(expected))
                for name, rows in expected.items():
                    self.assertEqual(restored[name], rows, name)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM django_session").fetchone()[0], 0)

    def test_pre_timezone_inventory_uses_original_evidence(self):
        with patch.dict(os.environ, PGTZ="Asia/Shanghai"):
            path = archive.backup(self.filepath)
            meta = archive.verify(path)
            with self.open_db() as db:
                prior = inventory(db, self.pg, legacy=True)
            self.assertNotIn("auth_group", prior["tables"])
            meta["inventory"] = prior
            archive.manifest(path).write_text(json.dumps(meta))
            target = self.destination()
            result = self.command("restore", path, "--to", target)
            self.restored(target)
            self.assertIn(prior["sha256"], result)
            self.assert_originals(target)

    def test_legacy_backup_remains_recoverable_with_explicit_verification_limits(self):
        path = archive.backup(self.filepath)
        info = archive.verify(path)
        info.pop("inventory")
        info["version"] = 1
        archive.manifest(path).write_text(json.dumps(info))
        self.assertIn("Legacy", self.command("verify", path))
        target = self.destination()
        result = self.command("restore", path, "--to", target)
        self.restored(target)
        self.assertIn("Legacy", result)
        self.assertNotIn("Content matched", result)
        self.assert_originals(target)

    def test_an_inventory_from_another_point_in_time_never_passes_restore(self):
        path = archive.backup(self.filepath)
        info = archive.verify(path)
        proof = info["inventory"]
        del proof["sha256"]
        proof["tables"]["ops_enquiry"]["sha256"] = "2" * 64
        proof["sha256"] = hashlib.sha256(encode(proof)).hexdigest()
        archive.manifest(path).write_text(json.dumps(info))
        target = self.destination()
        if self.pg:
            self.assertIn("catalogue only", self.command("verify", path))
        with self.assertRaisesRegex(CommandError, "Business inventory mismatch"):
            self.command("restore", path, "--to", target)
        if self.pg:
            # The CLI never drops a newly created database on operator failure.
            # Only the disposable test owns this randomly named destination.
            self.restored(target)
        else:
            self.assertFalse(Path(target).exists())
        with self.open_db() as db:
            self.assertEqual(
                db.execute("SELECT subject FROM ops_enquiry").fetchone()[0], "Pre-alert to Hamburg"
            )

    def test_reject_overwrite_incomplete_publication_and_damaged_archive(self):
        path = archive.backup(self.filepath)
        for file in (path, archive.manifest(path)):
            self.assertEqual(file.stat().st_mode & 0o077, 0)
        with self.assertRaisesRegex(CommandError, "already exists"):
            self.command("backup", "--output", path)
        existing = connection.settings_dict["NAME"] if self.pg else self.root / "source"
        with self.assertRaisesRegex(CommandError, "already exists"):
            self.command("restore", path, "--to", existing)
        index = archive.manifest(path)
        original = index.read_bytes()
        info = json.loads(original)
        info["inventory"]["files"] += 1
        index.write_text(json.dumps(info))
        with self.assertRaisesRegex(CommandError, "inventory digest"):
            self.command("verify", path)
        index.unlink()
        with self.assertRaisesRegex(CommandError, "already exists"):
            self.command("backup", "--output", path)
        self.assertFalse(index.exists())
        index.write_bytes(original)
        with path.open("ab") as output:
            output.write(b"x")
        with self.assertRaisesRegex(CommandError, "checksum mismatch"):
            self.command("restore", path, "--to", self.destination())
        with self.open_db() as db:
            self.assertEqual(
                db.execute("SELECT subject FROM ops_enquiry").fetchone()[0], "Pre-alert to Hamburg"
            )

    def test_supplier_evidence_is_verified_during_backup_and_restored_with_its_enquiry(self):
        raw = b"Port to port USD 500 surcharge included"
        owner = self.workspace.membership_set.get(user=self.owner)
        bid = SupplierBid.objects.create(
            workspace=self.workspace,
            number="SR1",
            enquiry_id=self.mail["id"],
            supplier="Depot",
            service="Door",
            edition=0,
            cargo={},
            requester=owner,
            channel="email",
            request_proof="Supplier request",
            due_at=timezone.now(),
        )
        BidDocument.objects.create(
            workspace=self.workspace,
            bid=bid,
            actor=owner,
            filename="price.txt",
            mime="text/plain",
            data=raw,
            checksum=hashlib.sha256(raw).hexdigest(),
        )
        if not self.pg:
            # Refresh the disposable disk copy after creating the supplier evidence.
            with closing(sqlite3.connect(self.root / "source")) as copy:
                connection.connection.backup(copy)
        good = archive.backup(self.filepath)
        self.assertEqual(archive.verify(good)["inventory"]["checked"], 5)
        target = self.destination()
        self.command("restore", good, "--to", target)
        self.restored(target)
        with self.open_db(target) as db:
            row = db.execute(
                "SELECT d.data, b.enquiry_id FROM ops_biddocument d JOIN ops_supplierbid b ON d.bid_id=b.id"
            ).fetchone()
            self.assertEqual((bytes(row[0]), row[1]), (raw, self.mail["id"]))
        with self.open_db() as db:
            db.execute("UPDATE ops_biddocument SET checksum='invalid'")
        with self.assertRaisesRegex(CommandError, "file checksum mismatch"):
            archive.backup(self.root / "unverified")

    def test_inconsistent_original_stops_publication_without_overwriting_other_backups(self):
        good = archive.backup(self.filepath)
        with self.open_db() as db:
            db.execute("UPDATE ops_attachment SET checksum='invalid'")
        failed = self.root / "unverified"
        with self.assertRaisesRegex(CommandError, "file checksum mismatch"):
            self.command("backup", "--output", failed)
        self.assertFalse(failed.exists())
        self.assertFalse(archive.manifest(failed).exists())
        self.assertIn("Verified", self.command("verify", good))

# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.utils import timezone

from ops.facts.models import Custody, Original
from ops.models import Attachment, Customer, Membership

from .test_correspondence import IntakeCase


class Vault(IntakeCase):
    def setUp(self):
        super().setUp()
        private = TemporaryDirectory()
        self.addCleanup(private.cleanup)
        self.root = Path(private.name)
        location = override_settings(EVIDENCE_ROOT=str(self.root), EVIDENCE_BUCKET="")
        location.enable()
        self.addCleanup(location.disable)

    def rule(self, storage="files", version=0, status=200, **kw):
        data = dict(
            storage=storage,
            immutable=False,
            archive_days=0,
            retention_days=10,
            reason="Records schedule 1",
        )
        return self.call("put", "evidence/policy", {**data, **kw}, status, version)

    def worker(self, action, **opts):
        buf = StringIO()
        call_command("evidence", action, workspace=self.workspace.pk, stdout=buf, **opts)
        return buf.getvalue()

    def item(self):
        row = Original.objects.get()
        self.path = f"evidence/retained/{row.uid}"
        return self.call("get", self.path)

    def change(self, item, action, status=200, **extra):
        return self.call(
            "post",
            self.path,
            dict(policy=item["policy"], action=action, reason="Request A11", **extra),
            status,
            item["version"],
        )

    def test_inventory_source_access_and_policy_version_during_review(self):
        self.data()
        item = self.item()
        self.assertEqual(item["source"], "attachments")
        self.assertEqual(item["events"][0]["action"], "retain")
        self.assertEqual(item["target"], Attachment.objects.get().pk)
        self.assertEqual(self.call("get", "evidence/retained", {"q": "PACKING"})["count"], 1)
        self.assertEqual(self.call("get", "evidence/retained", {"q": "other"})["count"], 0)
        rule = self.rule("database", retention_days=None)
        self.change(item, "hold", 409)
        self.assertEqual(self.item()["version"], item["version"])
        self.assertFalse(self.item()["held"])
        self.use(self.member("auditor"), self.workspace)
        self.assertEqual(self.call("get", "evidence/policy"), rule)
        self.rule("database", version=1, status=403)
        self.call("get", "evidence/retained", status=403)
        self.call("get", self.path, status=403)
        self.change(item, "archive", 403)
        self.assertEqual(Custody.objects.count(), 1)

    def test_new_policy_must_not_shorten_existing_terms(self):
        self.rule()
        self.data()
        first = self.item()
        self.assertTrue(first["due"])
        self.rule(version=1, retention_days=20)
        self.rule(version=2, retention_days=1)
        self.assertGreater(self.item()["deadline"], first["deadline"])
        self.rule(version=3, immutable=True, status=400)
        self.rule(version=3, archive_days=12, status=400)
        self.rule("s3", version=3, status=400)
        self.worker("archive")
        self.assertFalse(self.item()["disposal"])
        self.assertTrue(self.item()["archived"])
        self.assertIsNone(Original.objects.get().payload)
        self.worker("verify")
        self.assertEqual(self.call("get", "evidence/retained", {"state": "archived"})["count"], 1)
        file = next(p for p in self.root.rglob("*") if p.is_file())
        original = file.read_bytes()
        self.assertEqual(original, bytes(Attachment.objects.get().data))
        file.write_bytes(b"changed")
        with self.assertRaises(CommandError):
            self.worker("verify")
        self.use(self.member("ops"), self.workspace)
        self.call("get", self.path, status=403)
        self.call("get", "evidence/policy", status=403)
        self.use(self.owner, self.remote)
        self.call("get", self.path, status=404)

    def test_retention_hold_and_explicit_disposal_keep_business_source(self):
        self.rule()
        self.data()
        target = self.change(self.item(), "archive")
        self.assertIsNone(target["disposal"])
        self.change(target, "schedule", 409)
        day = timezone.now() + timedelta(days=11)
        with patch("django.utils.timezone.now", return_value=day):
            self.use(self.owner, self.workspace)
            expired = self.item()
            self.assertTrue(expired["disposal"])
            self.change(expired, "schedule", 409, confirm="old")
            held = self.change(expired, "hold")
            self.assertIsNone(held["disposal"])
            self.change(expired, "schedule", 409, confirm=expired["disposal"])
            self.change(held, "schedule", 409, confirm=expired["disposal"])
            released = self.change(held, "release")
            self.change(released, "schedule", 409, confirm=expired["disposal"])
            pending = self.change(released, "schedule", confirm=released["disposal"])
            self.assertTrue(pending["pending"])
            self.assertIsNone(pending["disposed"])
            self.change(pending, "hold")
            self.worker("dispose")
            self.assertIsNone(self.item()["disposed"])
            current = self.change(self.item(), "release")
            self.change(current, "schedule", confirm=current["disposal"])
            self.worker("dispose")
            self.worker("dispose")
            self.assertTrue(self.item()["disposed"])
            self.assertFalse([p for p in self.root.rglob("*") if p.is_file()])
            self.assertEqual(Custody.objects.filter(action="disposed").count(), 1)
            row = Original.objects.get()
            self.assertEqual(row.sha256, Attachment.objects.get().checksum)
            self.assertTrue(Attachment.objects.get().data)
            self.call("get", f"evidence/attachments/{row.target}/originals/{row.uid}", status=409)

    def test_revoking_authority_after_confirmation_blocks_the_worker(self):
        self.rule("database")
        self.data()
        self.worker("archive")
        day = timezone.now() + timedelta(days=15)
        with patch("django.utils.timezone.now", return_value=day):
            self.use(self.owner, self.workspace)
            expired = self.item()
            self.change(expired, "schedule", confirm=expired["disposal"])
            Membership.objects.filter(workspace=self.workspace, user=self.owner).update(
                role="viewer"
            )
            with self.assertRaises(CommandError):
                self.worker("dispose")
        self.assertTrue(Original.objects.get().payload)

    def test_baseline_marks_unknown_pre_upgrade_values(self):
        first = Customer.objects.create(workspace=self.workspace, number="OLD", name="Legacy")
        self.worker("baseline")
        self.worker("baseline")
        timeline = self.call("get", f"evidence/customers/{first.pk}")
        self.assertEqual(timeline["continuity"], "baseline")
        self.assertEqual(len(timeline["versions"]), 1)
        self.assertEqual(timeline["selected"]["after"]["name"], "Legacy")
        self.assertEqual(timeline["selected"]["actor"], "")

    @override_settings(EVIDENCE_BUCKET="isolated-receipts")
    @patch("ops.adapters.vault.enabled", return_value=("database", "s3"))
    @patch("ops.adapters.vault.connection")
    def test_simulated_lock_requires_immutable_version_and_readback(self, connection, enabled):
        store = connection.return_value = Mock()
        self.rule("s3", immutable=True)
        self.data()
        source = self.item()
        store.put_object.return_value = {}
        self.change(source, "archive", 409)
        store.put_object.return_value = {"VersionId": "V-2"}
        store.head_object.return_value = {"ObjectLockMode": "GOVERNANCE"}
        self.change(source, "archive", 409)
        self.assertTrue(Original.objects.get().payload)
        store.head_object.return_value = {
            "ObjectLockMode": "COMPLIANCE",
            "ObjectLockRetainUntilDate": timezone.now() + timedelta(days=12),
        }
        store.get_object.return_value = {"Body": BytesIO(b"wrong bytes")}
        self.change(source, "archive", 409)
        raw = bytes(Original.objects.get().payload)
        store.get_object.side_effect = lambda **kwargs: dict(Body=BytesIO(raw))
        archived = self.change(source, "archive")
        self.assertIsNone(Original.objects.get().payload)
        self.assertGreater(archived["locked_until"], source["deadline"])
        self.assertEqual(store.put_object.call_args.kwargs["IfNoneMatch"], "*")
        self.assertEqual(store.put_object.call_args.kwargs["ObjectLockMode"], "COMPLIANCE")
        self.assertEqual(store.get_object.call_args.kwargs["VersionId"], "V-2")
        store.get_object_legal_hold.return_value = {"LegalHold": {"Status": "ON"}}
        held = self.change(archived, "hold")
        self.assertTrue(held["held"])
        self.assertEqual(store.put_object_legal_hold.call_args.kwargs["VersionId"], "V-2")
        self.change(held, "release", 409)
        store.delete_object.assert_not_called()

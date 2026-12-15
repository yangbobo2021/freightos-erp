# SPDX-FileCopyrightText: 2026 yangbobo2021
from unittest.mock import patch
from uuid import uuid4

from django.utils import timezone

from ops.billing.models import BillLine
from ops.facts.models import FactRevision, Operation, Original
from ops.facts.seals import event_seal, operation_seal, revision_seal
from ops.models import Audit, Customer, Enquiry, Receipt

from .test_billing import BillCase
from .test_correspondence import IntakeCase, upload


class Captured(IntakeCase):
    def test_versions_role_and_idempotence(self):
        key = str(uuid4())
        data = {"terms_days": 41}
        path = f"customers/{self.client_org['id']}"
        for _ in range(2):
            self.call("patch", path, data, version=1, HTTP_IDEMPOTENCY_KEY=key)
        rows = FactRevision.objects.filter(resource="customer", workspace=self.workspace).order_by(
            "ordinal"
        )
        self.assertEqual(rows.count(), 2)
        first, last = rows
        self.assertIsNone(first.before)
        self.assertEqual(first.after, last.before)
        self.assertEqual(last.before["terms_days"], 30)
        self.assertEqual(last.after["terms_days"], 41)
        self.assertEqual(last.after["version"], 2)
        self.assertEqual(last.previous, first.seal)
        self.assertEqual(revision_seal(last), last.seal)
        op = last.operation
        self.assertEqual(op.seal, operation_seal(op))
        self.assertEqual(op.actor, self.owner)
        self.assertEqual(op.authority["role"], "admin")
        self.assertEqual(op.source, "PATCH /api/" + path + "/")
        self.assertEqual(len(op.events), 1)
        ev = Audit.objects.get(pk=op.events[0]["id"])
        self.assertEqual(ev.trail.operation, op)
        self.assertEqual(ev.trail.operation.events[0]["hash"], event_seal(ev))
        self.call("patch", path, data, version=1, status=409)
        self.assertEqual(rows.count(), 2)

    def test_atomic_failure_of_evidence_removes_receipt_business_and_event(self):
        key = str(uuid4())
        counts = [
            model.objects.count() for model in (Audit, Operation, FactRevision, Original, Receipt)
        ]
        with patch.object(FactRevision.objects, "bulk_create", side_effect=RuntimeError("offline")):
            with self.assertRaisesRegex(RuntimeError, "offline"):
                self.send(
                    {**self.letter, "file": upload("cargo.txt", "Weight 50 kg")},
                    HTTP_IDEMPOTENCY_KEY=key,
                )
        self.assertFalse(Enquiry.objects.exists())
        self.assertTrue(Customer.objects.exists())
        self.assertEqual(
            counts,
            [
                model.objects.count()
                for model in (Audit, Operation, FactRevision, Original, Receipt)
            ],
        )
        self.send(
            {**self.letter, "file": upload("cargo.txt", "Weight 50 kg")}, HTTP_IDEMPOTENCY_KEY=key
        )
        self.assertEqual(Enquiry.objects.count(), 1)
        self.assertEqual(Original.objects.count(), 1)


class LineCapture(BillCase):
    def test_set_writes_share_the_same_approved_record(self):
        payment = self.create("bills", self.draft(self.charge(), self.charge(1)))
        initial = FactRevision.objects.get(resource="freightbill")
        details = initial.operation.revisions.filter(resource="billline")
        self.assertEqual(details.count(), 2)
        self.assertEqual({d.after["bill"] for d in details}, {payment["id"]})
        self.act(payment, "cancel", reason="No longer required")
        self.assertFalse(BillLine.objects.filter(reserved=True).exists())
        released = FactRevision.objects.filter(resource="billline", ordinal=2)
        self.assertEqual(released.count(), 2)
        for row in released:
            self.assertTrue(row.before["reserved"])
            self.assertFalse(row.after["reserved"])
            self.assertEqual(row.operation.reasoning, "No longer required")


class History(IntakeCase):
    def test_historical_reconstruction_and_current_rights(self):
        path, review = self.data()
        quote = self.quote(review)
        timeline = self.call("get", "evidence/" + path)
        self.assertEqual(timeline["current"]["state"], "quoted")
        self.assertEqual(timeline["continuity"], "continuous")
        first = self.call("get", "evidence/" + path, {"at": 1})
        self.assertEqual(first["continuity"], "created")
        self.assertEqual(first["selected"]["after"]["state"], "new")
        self.assertEqual(first["selected"]["changed_since"]["state"], ["new", "quoted"])
        reviewed = self.call("get", "evidence/" + path, {"at": 2, "compare": 1})
        self.assertEqual(reviewed["selected"]["changes"]["state"], ["new", "reviewed"])
        self.assertIn("review", [e["action"] for e in reviewed["events"]])
        self.assertIn("quotes", [v["kind"] for v in reviewed["related"]])
        self.assertEqual(
            self.call("get", f"evidence/quotes/{quote['id']}")["current"]["customer"],
            self.client_org["id"],
        )
        self.use(self.member("ops"), self.workspace)
        visible = self.call("get", "evidence/" + path)
        self.assertNotIn("quotes", [v["kind"] for v in visible["related"]])
        self.assertNotIn(quote["number"], str(visible))
        self.assertIsNone(next(e for e in visible["events"] if e["action"] == "quote")["changes"])
        self.call("get", f"evidence/quotes/{quote['id']}", status=404)
        self.use(self.owner, self.remote)
        self.call("get", "evidence/" + path, status=404)

    def test_archive_download_digest_and_cross_source_check(self):
        path, review = self.data()
        source = self.call("get", "evidence/" + path)
        attachment = next(v for v in source["related"] if v["kind"] == "attachments")
        key = attachment["records"][0]["id"]
        record = self.call("get", f"evidence/attachments/{key}")
        item = record["originals"][0]
        self.assertEqual(item["name"], "packing.csv")
        target = f"evidence/attachments/{key}/originals/{item['uid']}"
        response = self.client.get("/api/" + target + "/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["X-Content-SHA256"], item["sha256"])
        self.assertEqual(b"".join(response.streaming_content), b"Packages,Volume\n14,1.3\n")
        self.call("get", f"evidence/{path}/originals/{item['uid']}", status=404)
        self.use(self.owner, self.remote)
        self.call("get", target, status=404)
        self.use(self.owner, self.workspace)
        Original.objects.filter(uid=item["uid"]).update(payload=b"wrong file")
        self.call("get", target, status=409)

    def test_local_and_utc_timestamps_verify_the_same_instant(self):
        with patch("django.utils.timezone.now", return_value=timezone.localtime()):
            path, review = self.data()
        history = self.call("get", "evidence/" + path)
        self.assertTrue(all(row["verified"] for row in history["versions"]))
        self.assertEqual(history["continuity"], "continuous")

    def test_missing_preupgrade_and_modified_event(self):
        older = Customer.objects.create(name="Earlier", workspace=self.workspace, number="LEGACY")
        key = f"customers/{older.pk}"
        first = self.call("get", "evidence/" + key)
        self.assertIsNone(first["selected"])
        self.assertEqual(first["continuity"], "unknown")
        self.call("patch", key, {"address": "New"}, version=1)
        change = self.call("get", "evidence/" + key)
        self.assertEqual(change["continuity"], "baseline")
        self.assertEqual(change["selected"]["changes"]["address"], ["", "New"])
        Customer.objects.filter(pk=older.pk).update(terms_days=8)
        self.call("patch", key, {"address": "Latest"}, version=2)
        gap = self.call("get", "evidence/" + key)
        self.assertEqual(gap["continuity"], "gap")
        Audit.objects.filter(pk=gap["events"][0]["id"]).update(changes={})
        self.call("get", "evidence/" + key, status=409)

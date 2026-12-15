# SPDX-FileCopyrightText: 2026 yangbobo2021
from unittest.mock import patch
from uuid import uuid4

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

# SPDX-FileCopyrightText: 2026 yangbobo2021
import io
import json
import zipfile
from hashlib import sha256

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ops.borders.models import Filing, FilingEvent
from ops.entries.guards import guard, guard_step
from ops.entries.models import Entry
from ops.models import Role, Shipment, Stage, Task

from .borders import BorderCase


class ReceiptTests(BorderCase):
    def setUp(self):
        super().setUp()
        self.job_model = Shipment.objects.get(pk=self.job0["id"])

    def packet(self, f, code=200):
        path = f"/api{f['link']}/download/handoff/?version={self.view(f)['version']}"
        result = self.client.get(path)
        self.assertEqual(result.status_code, code, getattr(result, "data", None))
        if code == 200:
            return zipfile.ZipFile(io.BytesIO(b"".join(result.streaming_content)))

    def test_packet_constrains_recipient_data_and_revalidates_files(self):
        p = self.profile(documents=[dict(kind="packing")])
        doc = self.doc(kind="packing", raw="Exact original")
        f = self.approved_filing(p=p)
        with self.packet(f) as z:
            manifest = json.loads(z.read("manifest.json"))
            self.assertEqual(manifest["recipient"], "River Broker")
            self.assertEqual(len(manifest["files"]), 4)
            for item in manifest["files"]:
                self.assertEqual(sha256(z.read(item["path"])).hexdigest(), item["sha256"])
            data = z.read("declaration.json")
            for private in (
                "customer_id",
                "Verified",
                "author_id",
                "proposal",
                "editor",
                "Signed authority",
                "file_version",
                "classification",
            ):
                self.assertNotIn(private.encode(), data)
            parsed = json.loads(data)
            self.assertEqual(parsed["invoices"][0]["items"][0]["local"]["EXTRA"], "000")
            self.assertIn(b"4901991100", z.read("items.csv"))
        self.use(self.member(Role.AUDITOR), self.workspace)
        self.packet(f, 404)
        self.use(self.owner, self.workspace)
        self.redo(doc)
        self.packet(f, 409)
        self.send(f, code=409)

    def test_broker_ack_hold_and_distinct_release_and_clearance(self):
        f = self.approved_filing()
        self.send(f, at=self.when(-30), code=400)
        self.send(f)
        self.packet(f, 404)
        self.notify(f, "ack", "A1", "")
        self.assertEqual(self.extra(f)["state"], "sent")
        self.assertFalse(self.extra(f)["authority_ref"])
        self.notify(f, "registered", "A1", "", 400)
        self.notify(f, "registered", "A2", "")
        self.notify(f, "accepted", "A3", "", 400)
        self.notify(f, "accepted", "A3")
        self.notify(f, "held", "A4", "AUTH-99", 400)
        self.notify(f, "held", "A4", at=self.when(1), code=400)
        self.notify(f, "held", "A4", at=self.when(-5), code=400)
        self.notify(f, "held", "A4")
        self.notify(f, "query", "A5")
        self.notify(f, "answer", "A6", code=400)
        reply = self.doc(raw="Requested material", kind="other")
        self.notify(f, "answer", "A6", document=reply["id"])
        self.assertEqual(self.extra(f)["state"], "query")
        self.notify(f, "released", "A7")
        self.act(f, "verify", self.ok, 400)
        with self.assertRaises(ValidationError):
            guard(self.job_model)
        self.verified(f)
        self.assertTrue(self.extra(f)["released_at"])
        self.assertIsNone(self.extra(f)["cleared_at"])
        guard_step(self.job_model, Stage.CLEARED, self.today)
        guard(self.job_model, at=timezone.now())
        with self.assertRaises(ValidationError):
            guard_step(self.job_model, Stage.CLOSED, self.today)
        self.notify(f, "cleared", "A8")
        self.verified(f)
        self.assertEqual(self.extra(f)["state"], "cleared")
        guard_step(self.job_model, Stage.CLOSED, self.today)
        self.assertFalse(
            Task.objects.filter(work_link=f["link"], completed_at__isnull=True).exists()
        )
        self.redo(reply)
        with self.assertRaises(ValidationError):
            guard(self.job_model)
        self.act({"link": "/work/entries/" + str(self.extra(f)["entry"])}, "postcheck", self.note)
        guard(self.job_model)

    def test_refusal_amendment_preserves_prior_reference_and_requires_new_review(self):
        e = self.approved()
        p = self.profile()
        f = self.dispatch(e, p)
        self.notify(f, "refused", "R1", "")
        self.verified(f)
        self.assertEqual(self.extra(e)["state"], "correction")
        self.approval(e)
        f2 = self.dispatch(e, p, "2")
        self.notify(f2, "accepted", "R2")
        self.notify(f2, "combined", "R3")
        self.verified(f2)
        self.notify(f2, "amend", "R4")
        with self.assertRaises(ValidationError):
            guard(self.job_model)
        self.verified(f2)
        self.assertEqual(self.extra(f2)["state"], "replaced")
        self.approval(e)
        last = Entry.objects.get().versions.first()
        self.assertEqual(last.prior_ref, "AUTH-42")
        self.assertEqual(last.payload["previous_reference"], "AUTH-42")
        self.assertEqual(last.revision, 3)
        f3 = self.dispatch(e, p, "3")
        self.notify(f3, "combined", "R5", "AUTH-45")
        self.verified(f3)
        self.assertEqual(self.extra(f3)["authority_ref"], "AUTH-45")
        self.assertEqual(self.extra(f2)["authority_ref"], "AUTH-42")
        self.assertEqual(self.extra(f)["state"], "refused")
        guard_step(self.job_model, Stage.CLOSED, self.today)

    def test_stale_suspensions_preempt_pending_release_and_cancel_requires_review(self):
        f = self.dispatch()
        self.notify(f, "combined", "01")
        self.notify(f, "held", "02")
        self.assertEqual(FilingEvent.objects.get(message_id="01").status, "declined")
        self.assertEqual(self.extra(f)["state"], "held")
        self.notify(f, "combined", "03")
        self.verified(f)
        guard(self.job_model)
        self.notify(f, "cancelled", "04")
        self.verified(f, result="decline")
        with self.assertRaises(ValidationError):
            guard(self.job_model)
        self.notify(f, "cancelled", "05")
        self.verified(f)
        self.assertEqual(Entry.objects.get().state, "void")
        guard_step(self.job_model, Stage.CANCELLED, self.today)

    def test_corrected_values_reused_only_after_clearance_same_profile_and_customer(self):
        p = self.profile()
        f = self.dispatch(p=p)
        self.notify(f, "combined", "01")
        self.verified(f)
        self.job0 = self.job()
        self.cargo0 = self.cargo(self.job0)
        self.bind(self.cls, self.cargo0)
        e = self.approved(shipment=self.job0["id"])
        f2 = self.prepare(e, p)
        values = self.act(f2, "prefill")["preview"]["options"][0]["values"]
        self.assertEqual(values["v_DECL"], "IM")
        self.assertEqual(values["v_LOCATION"], "WAREHOUSE")
        self.notify(f, "held", "A2")
        self.act(f2, "complete", dict(self.parts(f2), snapshot=values["snapshot"]), 409)

    def test_decision_rechecks_document_before_confirming_and_after(self):
        f = self.dispatch()
        doc = self.doc(kind="other", raw="Authority receipt")
        self.notify(f, "combined", "R-1", document=doc["id"])
        doc = self.redo(doc)
        self.verified(f, 400)
        self.verified(f, result="decline")
        self.notify(f, "combined", "R-1", document=doc["id"])
        self.verified(f)
        guard(self.job_model)
        self.redo(doc)
        with self.assertRaises(ValidationError):
            guard(self.job_model)
        self.assertEqual(Filing.objects.get().state, "cleared")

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

    def test_release_is_specific_to_each_filing_and_verified_notice(self):
        profile = self.profile()
        first = self.approved_filing(p=profile)
        original = self.job0
        self.job0 = self.job()
        self.cargo0 = self.cargo(self.job0)
        self.bind(self.cls, self.cargo0)
        second = self.approved_filing(e=self.approved(shipment=self.job0["id"]), p=profile)
        pair = (first, second)
        jobs = [Shipment.objects.get(pk=j["id"]) for j in (original, self.job0)]
        states = ["approved", "approved"]
        refs = ["", ""]
        release = [None, None]
        clearance = [None, None]
        ids = [[], []]

        def compare():
            for n, filing in enumerate(pair):
                result = self.extra(filing)
                self.assertEqual(result["state"], states[n])
                self.assertEqual(result["authority_ref"], refs[n])
                self.assertCountEqual([x["message_id"] for x in result["events"]], ids[n])
                self.assertEqual(result["released_at"], release[n])
                self.assertEqual(result["cleared_at"], clearance[n])
                if release[n] and states[n] in ("released", "cleared"):
                    guard(jobs[n])
                else:
                    with self.assertRaises(ValidationError):
                        guard(jobs[n])
                if clearance[n] and states[n] == "cleared":
                    guard_step(jobs[n], Stage.CLOSED, self.today)
                else:
                    with self.assertRaises(ValidationError):
                        guard_step(jobs[n], Stage.CLOSED, self.today)

        compare()
        for n, f in enumerate(pair):
            identifier = f"SUB-{n}"
            self.send(f, identifier)
            ids[n].append(identifier)
            states[n] = "sent"
            compare()
            for phase, expected in (
                ("ack", "sent"),
                ("registered", "registered"),
                ("accepted", "accepted"),
                ("held", "held"),
                ("query", "query"),
            ):
                identifier = f"{phase.upper()}-{n}"
                if phase == "accepted":
                    refs[n] = f"AUTH-{n}"
                self.notify(f, phase, identifier, refs[n])
                ids[n].append(identifier)
                states[n] = expected
                compare()
            self.notify(f, "released", f"BAD-{n}", "", 400)
            self.notify(f, "combined", f"WRONG-{n}", f"AUTH-{1 - n}", 400)
            compare()

        for n, phases in ((1, ("combined",)), (0, ("released", "cleared"))):
            f = pair[n]
            for phase in phases:
                identifier = f"{phase.upper()}-{n}"
                self.notify(f, phase, identifier, refs[n])
                ids[n].append(identifier)
                self.act(f, "verify", self.ok, 400)
                compare()
                (event,) = [
                    item for item in self.extra(f)["events"] if item["message_id"] == identifier
                ]
                self.assertEqual((event["kind"], event["status"]), (phase, "review"))
                self.verified(f)
                if phase in ("released", "combined"):
                    release[n] = event["at"]
                if phase in ("cleared", "combined"):
                    clearance[n] = event["at"]
                states[n] = "cleared" if clearance[n] else "released"
                compare()

        # While the other filing is cleared, the pending decision on this one
        # must be superseded by an inspection or a request for documents.
        def arrive(n, kind, key):
            identifier = f"{key}-{n}"
            self.notify(pair[n], kind, identifier, refs[n])
            ids[n].append(identifier)
            return identifier

        def event(n, key):
            snapshot = self.extra(pair[n])
            self.assertEqual((snapshot["state"], snapshot["authority_ref"]), (states[n], refs[n]))
            self.assertCountEqual([row["message_id"] for row in snapshot["events"]], ids[n])
            return next(row for row in snapshot["events"] if row["message_id"] == key)

        for n, pause in enumerate(("held", "query")):
            f = pair[n]
            arrive(n, "held", "RECHECK")
            states[n] = "held"
            release[n] = clearance[n] = None
            compare()
            if n == 0:
                permitted = arrive(n, "released", "RESTORE")
                compare()
                self.verified(f)
                states[n] = "released"
                release[n] = event(n, permitted)["at"]
                compare()
            interrupted = arrive(n, "cleared" if n == 0 else "combined", "INTERRUPTED")
            self.assertEqual(event(n, interrupted)["status"], "review")
            compare()
            arrive(n, pause, "PAUSE")
            states[n] = pause
            release[n] = clearance[n] = None
            self.assertEqual(event(n, interrupted)["status"], "declined")
            compare()
            self.verified(f, 400)
            compare()
            fresh = arrive(n, "combined", "FRESH")
            compare()
            self.verified(f)
            states[n] = "cleared"
            release[n] = clearance[n] = event(n, fresh)["at"]
            compare()
            # Declining a reported cancellation must not reinstate the
            # permission conveyed by a previous approved receipt.
            cancelled = arrive(n, "cancelled", "CANCEL")
            states[n] = "held"
            self.assertEqual(event(n, cancelled)["status"], "review")
            compare()
            self.verified(f, result="decline")
            self.assertEqual(event(n, cancelled)["status"], "declined")
            compare()
            self.verified(f, 400)
            compare()
            final = arrive(n, "combined", "RECONFIRM")
            self.verified(f)
            states[n] = "cleared"
            release[n] = clearance[n] = event(n, final)["at"]
            compare()

        for n, f in enumerate(pair):
            self.notify(f, "held", f"STOP-{n}", refs[n])
            ids[n].append(f"STOP-{n}")
            states[n] = "held"
            release[n] = clearance[n] = None
            compare()

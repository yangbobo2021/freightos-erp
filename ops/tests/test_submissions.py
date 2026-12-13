# SPDX-FileCopyrightText: 2026 yangbobo2021
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile

from ops.models import Audit, Document, Role, Task
from ops.portal.models import PaperIssue
from ops.teamwork.access import requirements

from .portal import PortalCase


class SubmissionTests(PortalCase):
    def setUp(self):
        super().setUp()
        self.j = self.job()
        self.a = self.enter(
            permissions=["track", "documents"], scope="selected", jobs=[self.j["id"]]
        )

    def request_paper(self, code=201, **kw):
        return self.add(
            "client-papers",
            dict(
                dict(
                    shipment=self.j["id"],
                    access=self.a["id"],
                    kind="packing",
                    message="Please supply a complete packing list",
                    due=self.date(2),
                ),
                **kw,
            ),
            code,
        )

    def upload(
        self, path, version, data=b"Packages: 8\nWeight: 50", name="packing.txt", code=200, **kw
    ):
        return self.post(
            path,
            dict(file=SimpleUploadedFile(name, data), note="Original records"),
            code,
            version=version,
            format="multipart",
            **kw,
        )

    def accept(self, item, code=200, decision="accept", message="Submitted for review"):
        return self.act(item, "receive", dict(decision=decision, message=message), code)

    def transfer(self, code=201, **kw):
        return self.post(
            "papers",
            dict(
                dict(
                    shipment=self.j["id"],
                    kind="invoice",
                    file=SimpleUploadedFile("Original.txt", b"Supplier bill"),
                ),
                **kw,
            ),
            code,
            version=self.j["version"],
            format="multipart",
        )

    def test_return_upload_new_revision_preserves_receipt_and_staged_document(self):
        r = self.request_paper()
        path = f"papers/{r['id']}"
        current = self.retrieve(path)
        self.assertEqual(self.retrieve("papers?view=action")["count"], 1)
        self.assertEqual(current["state"], "requested")
        self.advance(self.j, "cancelled", 400)
        self.patch(self.j, customer=self.other["id"], code=400)
        self.request_paper(400)
        self.upload(path, current["version"], name="old.pdf", code=400)
        key = str(uuid4())
        res = self.upload(path, current["version"], key=key)
        self.assertEqual(self.upload(path, current["version"], key=key), res)
        self.upload(path, current["version"], data=b"changed", key=key, code=409)
        self.assertEqual(self.retrieve("papers?view=office")["count"], 1)
        self.assertEqual(self.retrieve(path + "/files/1"), b"Packages: 8\nWeight: 50")
        self.assertFalse(Document.objects.exists())
        task = Task.objects.get(work_link=r["link"], completed_at=None)
        self.assertEqual(requirements(task).operation, "receive")
        self.assertIn("8", str(self.view(r)["content"]))
        self.accept(r, decision="return", message="Please verify package count")
        updated = self.retrieve(path)
        self.assertEqual(updated["state"], "change")
        self.assertEqual(updated["issues"][0]["reply"], "Please verify package count")
        self.upload(path, updated["version"], code=400)
        self.upload(path, updated["version"], data=b"Packages: 5\nWeight: 250")
        self.accept(r)
        self.assertFalse(Task.objects.filter(work_link=r["link"], completed_at=None).exists())
        full = self.retrieve(path)
        self.assertEqual(full["revision"], 2)
        self.assertEqual([x["decision"] for x in full["issues"]], ["accept", "return"])
        doc = Document.objects.get()
        self.assertIsNone(doc.reviewed_by_id)
        self.assertEqual(doc.checksum, full["issues"][0]["checksum"])
        self.assertEqual(str(doc.fields["packages"]), "5")
        self.assertEqual(self.extra(r)["document"], doc.pk)
        self.assertEqual(Audit.objects.filter(action="client_upload").count(), 2)
        self.assertNotIn("fields", str(full))
        self.assertNotIn("decided_by", str(full))
        self.retrieve(path + "/files/3", 404)

    def test_self_submission_rejects_wrong_scope_and_requires_valid_document_rights(self):
        other = self.job()
        self.request_paper(400, shipment=other["id"])
        self.transfer(404, shipment=other["id"])
        self.transfer(400, kind="mbl")
        self.transfer(400, file=SimpleUploadedFile("Invoice.txt", b""))
        self.transfer(400, file=SimpleUploadedFile("Invoice.unknown", b"U"))
        rec = self.transfer()
        self.transfer(400)
        item = dict(link=f"/work/client-papers/{rec['id']}")
        self.login(self.member(Role.SALES))
        self.call("get", item["link"][1:], status=403)
        self.login()
        self.access = self.grant(
            self.access, "change", permissions=["track"], scope="account", until=self.date(9)
        )
        self.retrieve(f"papers/{rec['id']}", 403)
        self.act(item, "void", dict(evidence="Submitted in error"))
        self.assertEqual(self.extra(item)["state"], "void")
        self.advance(self.j, "cancelled")

    def test_stale_or_damaged_original_rejected_before_staging(self):
        r = self.request_paper()
        path = f"papers/{r['id']}"
        self.upload(path, 300, code=409)
        self.upload(path, r["version"])
        PaperIssue.objects.update(data=b"different")
        self.retrieve(path + "/files/1", 409)
        self.accept(r, 409)
        self.assertFalse(Document.objects.exists())
        self.assertEqual(self.retrieve(path)["state"], "received")

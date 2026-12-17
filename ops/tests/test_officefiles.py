# SPDX-FileCopyrightText: 2026 yangbobo2021
from hashlib import sha256

from django.utils import timezone

from ops.dossiers.models import Dossier
from ops.models import Document, Milestone, Shipment

from .packets import ArrivalCase
from .trade import TradeCase


class DeliveryTests(ArrivalCase, TradeCase):
    def pending(self):
        rows = self.call("get", "decisions", {"group": "docs"})["results"]
        duties = [v for v in rows if v["kind"].startswith("transfer-")]
        for row in duties:
            self.assertIsNotNone(row["responsibility"]["id"], row["kind"])
            self.assertTrue(row["responsibility"]["name"])
        return {v["kind"] for v in duties}

    def test_recalling_a_batch_clears_pending_actions_without_erasing_decisions(self):
        p, _ = self.packet_for(self.job)
        x = self.release(self.write(p))
        y = self.receive(x, self.read(x))
        self.assertEqual(self.pending(), {"transfer-file"})
        y = self.act_on(y, "files/1/take", result="accepted")
        self.assertEqual(self.pending(), {"transfer-file"})
        self.login()
        self.assertEqual(self.pending(), {"transfer-receipt"})
        self.act(p, "reopen", dict(evidence="Replaced before posting"))
        self.assertEqual(self.pending(), set())
        self.assertTrue(self.call("get", f"responsibilities/receipttransfer/{x['id']}")["ended"])
        self.use(self.owner, self.remote)
        self.assertEqual(self.pending(), set())
        self.assertTrue(self.call("get", f"responsibilities/filetransfer/{x['id']}")["ended"])
        files = self.call("get", f"transfers/{x['id']}")["files"]
        self.assertFalse(any(v["pending"] or v["available"] for v in files))
        self.assertTrue(files[0]["document"])
        self.act_on(y, "files/2/take", 409, result="returned")

    def packet_for(self, j, recipient=None, *, supplement=False):
        p = self.packet(
            j, recipient=recipient or self.recipient.name, medium="electronic", purpose="trade"
        )
        d = self.document(j, kind="packing", text="Outer carton list")
        second = self.document(j, kind="invoice", text="Approved commercial copy")
        lines = [
            dict(name="Private list", kind="packing", document=d["id"]),
            dict(name="Private price", kind="invoice", document=second["id"]),
        ]
        if supplement:
            extra = self.document(j, kind="invoice", text="Accessory invoice 708")
            lines.append(dict(name="Staff price", kind="invoice", document=extra["id"]))
        self.act(
            p,
            "list",
            dict(
                items=lines,
                evidence="Checked original",
            ),
        )
        self.submit(p)
        return p, d

    def write(self, p):
        return self.draft(packs=[p["id"]], fields=["documents", "parties"])

    def release(self, x):
        self.use(self.issuing_lead, self.workspace)
        sent = self.act_on(x, "publish", files_reviewed=True)
        self.use(self.owner, self.remote)
        return self.call("get", f"transfers/{sent['id']}")

    def file(self, x, status=200, slot=1):
        response = self.client.get(f"/api/transfers/{x['id']}/files/{slot}/")
        self.assertEqual(response.status_code, status)
        if status == 200:
            return b"".join(response.streaming_content)

    def test_select_only_reviewed_local_agent_files_then_reconcile_each_receipt(self):
        p, _ = self.packet_for(self.job, supplement=True)
        choices = self.call(
            "get",
            "transfers/papers",
            {"link": self.link["id"], "kind": "shipment", "source": self.job["id"]},
        )
        self.assertEqual([v["id"] for v in choices], [p["id"]])
        self.call("post", "transfers", dict(self.spec, fields=["documents"]), 400)
        self.call("post", "transfers", dict(self.spec, packs=[p["id"]]), 400)
        x = self.write(p)
        self.assertEqual(self.file(x), b"Outer carton list")
        self.use(self.owner, self.remote)
        self.file(x, 404)
        self.use(self.issuing_lead, self.workspace)
        self.act_on(x, "publish", 409)
        x = self.release(x)
        self.assertNotIn("Private list", str(x))
        self.assertNotIn("Private price", str(x))
        self.assertNotIn("Staff price", str(x))
        for slot, expected in [
            (1, b"Outer carton list"),
            (2, b"Approved commercial copy"),
            (3, b"Accessory invoice 708"),
        ]:
            self.assertEqual(self.file(x, slot=slot), expected)
            self.assertEqual(
                x["data"]["documents"][slot - 1]["checksum"], sha256(expected).hexdigest()
            )
        self.assertEqual(Dossier.objects.get(pk=p["id"]).state, "sent")
        self.act_on(x, "files/1/take", 409, result="accepted")
        received = self.receive(x, self.read(x))
        self.assertFalse(Document.objects.filter(workspace=self.remote).exists())
        take = self.act_on(received, "files/1/take", result="accepted")
        local = Document.objects.get(workspace=self.remote)
        self.assertEqual(local.checksum, x["data"]["documents"][0]["checksum"])
        self.assertIsNone(local.reviewed_by)
        self.assertEqual(take["files"][0]["document"], local.pk)
        self.act_on(take, "files/1/take", 409, result="accepted")
        extra = self.act_on(take, "files/3/take", result="accepted")
        self.act_on(extra, "files/3/take", 409, result="accepted")
        saved = Document.objects.filter(workspace=self.remote).exclude(pk=local.pk).get()
        self.assertEqual(extra["files"][2]["document"], saved.pk)
        (job,) = received["local"]
        for doc, kind, raw in [
            (local, "packing", b"Outer carton list"),
            (saved, "invoice", b"Accessory invoice 708"),
        ]:
            self.assertEqual((doc.shipment_id, doc.kind, bytes(doc.data)), (job, kind, raw))
            self.assertEqual(doc.checksum, sha256(raw).hexdigest())
            self.assertIsNone(doc.reviewed_by_id)
        mixed = self.act_on(extra, "files/2/take", result="returned")
        self.assertEqual(
            [(a["slot"], a["result"], a["document"]) for a in mixed["files"]],
            [(1, "accepted", local.pk), (2, "returned", None), (3, "accepted", saved.pk)],
        )
        receipts = [a["receipt"] for a in mixed["files"]]
        self.assertTrue(all(code.startswith("DR") for code in receipts))
        self.assertEqual(len(set(receipts)), 3)
        self.assertCountEqual(
            Document.objects.filter(workspace=self.remote).values_list("pk", flat=True),
            [local.pk, saved.pk],
        )
        self.assertEqual(bytes(local.data), b"Outer carton list")
        self.file(x, 409, 2)
        self.assertEqual(Dossier.objects.get(pk=p["id"]).state, "sent")
        self.login()
        sent = self.call("get", f"transfers/{x['id']}")
        self.assertTrue(all("document" not in a for a in sent["files"]))
        self.assertEqual([a["receipt"] for a in sent["files"]], receipts)
        posted = self.act_on(sent, "files/1/post")
        self.assertEqual([bool(a["posted"]) for a in posted["files"]], [True, False, False])
        self.assertEqual(Dossier.objects.get(pk=p["id"]).state, "sent")
        self.act_on(posted, "files/1/post", 409)
        next_post = self.act_on(posted, "files/3/post")
        self.assertEqual([bool(a["posted"]) for a in next_post["files"]], [True, False, True])
        self.assertEqual(Dossier.objects.get(pk=p["id"]).state, "sent")
        outcome = self.act_on(next_post, "files/2/post")
        self.assertEqual([bool(a["posted"]) for a in outcome["files"]], [True, True, True])
        actual = Dossier.objects.get(pk=p["id"])
        self.assertEqual(actual.state, "change")
        for line, result, ref in zip(
            actual.items.order_by("pk"), ("accepted", "returned", "accepted"), receipts, strict=True
        ):
            self.assertEqual((line.state, line.receipt), (result, ref + " · " + x["number"]))

    def test_documents_with_other_audience_and_revoked_delivery_cannot_be_shared(self):
        p, _ = self.packet_for(self.job, "Different agent")
        self.call("post", "transfers", dict(self.spec, packs=[p["id"]], fields=["documents"]), 400)
        another = self.source_job()
        other, d = self.packet_for(another)
        self.call(
            "post", "transfers", dict(self.spec, packs=[other["id"]], fields=["documents"]), 400
        )
        self.spec["source"] = another["id"]
        x = self.release(self.write(other))
        self.file(x)
        self.login()
        self.act(other, "reopen", dict(evidence="Review second edition"))
        self.use(self.owner, self.remote)
        self.file(x, 409)
        self.assertFalse(Document.objects.filter(workspace=self.remote).exists())

    def test_original_content_rechecked_at_publish_and_download(self):
        p, d = self.packet_for(self.job)
        x = self.write(p)
        Document.objects.filter(pk=d["id"]).update(data=b"Changed attachment")
        self.use(self.issuing_lead, self.workspace)
        self.act_on(x, "publish", 409, files_reviewed=True)
        self.assertEqual(Dossier.objects.get(pk=p["id"]).state, "ready")
        Document.objects.filter(pk=d["id"]).update(data=b"Outer carton list")
        x = self.release(x)
        self.file(x)
        Document.objects.filter(pk=d["id"]).update(data=b"Late change")
        self.file(x, 409)

    def test_destination_shares_recorded_event_only_sender_independently_checks(self):
        x = self.publish(self.draft())
        received = self.receive(x, self.read(x))
        self.assertEqual(received["progress"]["options"], [])
        j = Shipment.objects.get(workspace=self.remote)
        m = Milestone.objects.create(
            workspace=self.remote,
            shipment=j,
            stage="arrived",
            actor=j.owner,
            occurred_on=timezone.localdate(),
            evidence="Internal warehouse record",
        )
        other = self.existing()
        unrelated = Milestone.objects.create(
            workspace=self.remote,
            shipment_id=other["id"],
            stage="booked",
            actor=j.owner,
            occurred_on=timezone.localdate(),
            evidence="Other",
        )
        self.act_on(received, "progress/send", 404, milestone=unrelated.pk)
        sent = self.act_on(
            received, "progress/send", milestone=m.pk, evidence="Private disclosure decision"
        )
        self.assertEqual(sent["progress"]["options"], [])
        self.act_on(sent, "progress/send", 409, milestone=m.pk)
        self.login()
        self.assertEqual(self.pending(), {"transfer-progress"})
        source = self.call("get", f"transfers/{x['id']}")
        self.assertNotIn("Private disclosure", str(source))
        self.assertNotIn("Internal warehouse", str(source))
        event = source["progress"]["events"][0]
        self.assertEqual(event["source"], self.job["number"])
        self.assertEqual(event["zone"], "America/Los_Angeles")
        self.assertEqual(event["stage"], "arrived")
        result = self.act_on(source, "progress/check", notice=event["notice"])
        self.assertEqual(self.pending(), set())
        self.act_on(result, "progress/check", 409, notice=event["notice"])
        self.assertEqual(Shipment.objects.get(pk=self.job["id"]).stage, "draft")

    def test_progress_is_opt_in_and_rechecked_on_every_action(self):
        x = self.publish(self.draft(fields=["parties"]))
        received = self.receive(x, self.read(x))
        self.assertNotIn("progress", received)
        self.act_on(received, "progress/send", 409, milestone=1)

    def test_data_return_includes_only_local_houses_visible_versions_and_received_files(self):
        import json
        from io import BytesIO
        from tempfile import NamedTemporaryFile
        from zipfile import ZipFile

        from ops.continuity.handback import build
        from ops.models import Membership

        def inspect(office):
            admin = Membership.objects.get(workspace=office, user=self.owner)
            with NamedTemporaryFile() as dest:
                build(dest, office.pk, office.name, admin.pk, "Counterparty closeout authorization")
                dest.seek(0)
                archive = BytesIO(dest.read())
            with ZipFile(archive) as z:
                transfers = [
                    json.loads(row)["record"]
                    for row in z.read("records/officetransfer.jsonl").splitlines()
                ]
                files = [
                    z.read(name) for name in z.namelist() if name.startswith("originals/document/")
                ]
                content = b"".join(z.read(name) for name in z.namelist()).decode("utf8", "replace")
                self.assertNotIn(self.invitation["code"], content)
                return transfers, files, content

        packet, _ = self.packet_for(self.job)
        draft = self.write(packet)
        remote = inspect(self.remote)
        self.assertEqual(remote[:2], ([], []))
        self.assertNotIn("Private margin", remote[2])
        issued = self.release(draft)
        incoming, files, content = inspect(self.remote)
        self.assertEqual(len(incoming), 1)
        self.assertEqual(incoming[0]["data"], issued["data"])
        for field in ("author", "source", "reviewer", "basis", "author_id", "reviewer_id"):
            self.assertNotIn(field, incoming[0])
        self.assertEqual(files, [])
        for private in (
            "Private list",
            "Private price",
            "Internal price",
            "Private margin",
            "Internal master",
            "credit 60 days",
        ):
            self.assertNotIn(private, content)
        local = self.receive(issued, self.read(issued))
        self.act_on(local, "files/1/take", result="accepted")
        incoming, files, _ = inspect(self.remote)
        self.assertEqual(files, [b"Outer carton list"])
        self.assertTrue(incoming[0]["files"][0]["document"])
        outgoing, files, content = inspect(self.workspace)
        self.assertIn("basis", outgoing[0])
        self.assertNotIn("document", outgoing[0]["files"][0])
        self.assertCountEqual(files, [b"Outer carton list", b"Approved commercial copy"])
        self.assertNotIn("collections due", content)

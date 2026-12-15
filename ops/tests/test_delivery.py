# SPDX-FileCopyrightText: 2026 yangbobo2021
from hashlib import sha256
from uuid import uuid4

from ops.dispatches.models import DispatchEdition, DispatchLog
from ops.dossiers.models import Dossier
from ops.models import Document, Task

from .portal import ClientTools
from .test_dispatches import DispatchCase


class DeliveryTests(ClientTools, DispatchCase):
    def publish(self, n, code=200, who=None):
        self.act(
            n,
            "publish",
            dict(contact=(who or self.access)["id"], evidence="Signed authorization"),
            code,
        )
        return f"notices/{self.edition(n).pk}"

    def outgoing(self):
        j = self.booked()
        p, doc = self.documents(j)
        n = self.draft(self.plan(j, topic="documents", pack=p["id"]), reply=True)
        self.review(n)
        return j, n, p, doc

    def test_only_approved_version_and_named_party_receive_the_notice(self):
        j = self.booked()
        n = self.draft(self.plan(j, topic="confirm"), reply=True)
        a = self.enter(self.client_org, permissions=["track"])
        self.assertEqual(self.retrieve("notices")["count"], 0)
        self.review(n)
        self.assertEqual(self.retrieve("notices")["count"], 0)
        guest = self.visitor
        b = self.enter(self.client_org, username="another@example.org", permissions=["track"])
        path = self.publish(n, who=a)
        self.retrieve(path, 404)
        self.assertEqual(self.retrieve("notices")["count"], 0)
        self.access = a
        self.visitor = guest
        records = self.retrieve("notices?q=" + j["number"] + "&view=reply")
        self.assertEqual(records["count"], 1)
        info = self.retrieve(path)
        for word in (
            "COST CONFIDENTIAL",
            "Written permission",
            "NOT A PUBLIC CODE",
            "Signed authorization",
            "PRIVATE CONTACT",
            b["username"],
            "suggestion",
        ):
            self.assertNotIn(word, str(info))
        self.assertEqual(info["text"], self.edition(n).text)
        key = str(uuid4())
        data = dict(action="amend", note="Please correct the date")
        self.post(path, data, 409, version=1)
        response = self.post(path, data, 200, key=key, version=info["version"])
        self.assertEqual(response, self.post(path, data, 200, key=key, version=info["version"]))
        self.post(path, dict(data, note="duplicate"), 409, key=key, version=info["version"])
        self.assertEqual(self.edition(n).state, "change")
        log = DispatchLog.objects.get(kind="amend")
        self.assertEqual(log.visitor_id, a["id"])
        self.assertIsNone(log.actor_id)
        self.assertIn("Please correct the date", str(self.view(n)))
        self.assertTrue(Task.objects.filter(work_link=n["link"], completed_at=None).exists())
        self.assertEqual(self.retrieve("notices?view=answered")["count"], 1)
        self.assertEqual(self.retrieve("notices?view=reply")["count"], 0)

    def test_documents_permission_revocation_for_a_selected_shipment(self):
        j, n, p, doc = self.outgoing()
        self.enter(self.client_org, permissions=["track"])
        self.publish(n, 400)
        changed = dict(permissions=["track", "documents"], scope="selected", until=self.date(20))
        self.access = self.grant(self.access, "change", jobs=[self.booked()["id"]], **changed)
        self.publish(n, 400)
        self.access = self.grant(self.access, "change", jobs=[j["id"]], **changed)
        path = self.publish(n)
        file = path + "/files/1"
        self.retrieve(file)
        initial = self.retrieve(path)
        self.access = self.grant(
            self.access, "change", permissions=["track"], scope="account", until=self.date(2)
        )
        self.retrieve(file, 403)
        self.retrieve(path, 404)
        for action in ("accepted", "returned"):
            self.post(
                path,
                dict(
                    action=action,
                    note="After withdrawal",
                    index=1,
                    pack_version=initial["pack_version"],
                ),
                404,
                version=initial["version"],
            )
        pack = Dossier.objects.get(pk=p["id"])
        self.assertEqual(pack.history.get().receipts, [])
        self.assertEqual(pack.items.get(document_id=doc["id"]).state, "sent")
        self.assertEqual(pack.version, initial["pack_version"])
        self.assertEqual(self.retrieve("notices")["count"], 0)
        self.assertEqual(self.extra(p)["state"], "sent")

    def test_house_doc_hash_and_item_receipt_are_independent_of_notice(self):
        j, n, p, doc = self.outgoing()
        edition = self.edition(n)
        approved = (edition.pk, edition.revision, j["id"], edition.text, edition.digest)
        self.assertTrue(edition.text and edition.digest)
        self.enter(self.client_org)
        path = self.publish(n)
        info = self.retrieve(path)
        edition = self.edition(n)
        self.assertEqual(
            (edition.pk, edition.revision, j["id"], edition.text, edition.digest), approved
        )
        self.assertEqual(
            (info["id"], info["revision"], info["shipment"], info["text"], info["digest"]),
            approved,
        )
        self.assertEqual(info["files"], 1)
        self.assertNotIn("PRIVATE LABEL", str(info))
        self.assertEqual(info["attachments"][0]["checksum"], doc["checksum"])
        file = path + "/files/1"
        self.retrieve(path + "/files/2", 404)
        raw = self.retrieve(file)
        self.assertEqual(raw, bytes(Document.objects.get(pk=doc["id"]).data))
        self.assertEqual(info["attachments"][0]["checksum"], sha256(raw).hexdigest())
        self.assertEqual(self.retrieve("notices?view=files")["count"], 1)
        self.post(
            path, dict(action="confirm", note="Message collected"), 200, version=info["version"]
        )
        self.assertEqual(self.extra(p)["state"], "sent")
        info = self.retrieve(path)
        edition.refresh_from_db()
        self.assertEqual(
            (info["outcome"], edition.state, edition.reply),
            ("confirm", "confirmed", "Message collected"),
        )
        self.assertEqual(info["attachments"][0]["result"], "sent")
        data = dict(
            action="accepted", index=1, pack_version=info["pack_version"], note="Original verified"
        )
        self.post(path, dict(data, pack_version=1), 409, version=info["version"])
        self.post(path, data, 200, version=info["version"])
        self.post(path, data, 409, version=info["version"])
        self.assertEqual(self.extra(p)["state"], "complete")
        self.assertEqual(self.retrieve(path)["attachments"][0]["result"], "accepted")
        self.assertEqual(self.retrieve("notices?view=files")["count"], 0)
        receipt = Dossier.objects.get(pk=p["id"]).history.get().receipts[0]
        self.assertEqual(receipt["client"], self.access["id"])
        self.assertNotIn("actor", receipt)
        self.act(n, "hide", dict(evidence="End of access"))
        self.retrieve(file, 404)
        self.retrieve(path, 404)
        self.assertEqual(self.edition(n).state, "confirmed")
        self.assertIn("End of access", str(self.view(n)))

    def publish_pair(self):
        job = self.booked()
        pack = self.packet(
            job, recipient=self.client_org["name"], medium="electronic", purpose="trade"
        )
        files = [("invoice", "Sale 101"), ("packing", "Packing 707")]
        doc_ids = [self.document(job, kind, text=source)["id"] for kind, source in files]
        self.act(
            pack,
            "list",
            dict(
                items=[
                    dict(kind=kind, name="Staff note " + kind, document=pk)
                    for (kind, _), pk in zip(files, doc_ids, strict=True)
                ],
                evidence="Compared",
            ),
        )
        self.submit(pack)
        notice = self.draft(self.plan(job, topic="documents", pack=pack["id"]), reply=True)
        self.review(notice)
        self.enter(self.client_org)
        path = self.publish(notice)
        return pack, files, doc_ids, path

    def test_bad_file_prevents_acceptance_but_returns_work_to_office(self):
        pack, files, doc_ids, path = self.publish_pair()
        info = self.retrieve(path)
        self.assertEqual(len(info["attachments"]), 2)
        first, second = [text.encode() for _, text in files]
        self.assertEqual(
            [v["checksum"] for v in info["attachments"]],
            [sha256(first).hexdigest(), sha256(second).hexdigest()],
        )
        Document.objects.filter(pk=doc_ids[1]).update(data=b"changed bytes")
        self.assertEqual(self.retrieve(path + "/files/1"), first)
        self.retrieve(path + "/files/2", 409)
        data = dict(action="accepted", index=2, pack_version=info["pack_version"], note="Mismatch")
        self.post(path, data, 409, version=info["version"])
        packet = Dossier.objects.get(pk=pack["id"])
        self.assertEqual(packet.history.get().receipts, [])
        self.post(path, dict(data, index=1, note="Sale checked"), 200, version=info["version"])
        current = self.retrieve(path)
        self.assertEqual([a["result"] for a in current["attachments"]], ["accepted", "sent"])
        open_work = Task.objects.filter(work_link=pack["link"], completed_at=None)
        previous = open_work.get()
        self.post(
            path,
            dict(data, action="returned", pack_version=current["pack_version"]),
            200,
            version=current["version"],
        )
        self.assertEqual(self.extra(pack)["state"], "change")
        correction = open_work.get()
        self.assertNotEqual(correction.pk, previous.pk)
        self.assertEqual(
            (correction.priority, correction.owner_id, correction.shipment_id),
            ("high", packet.owner_id, packet.shipment_id),
        )
        previous.refresh_from_db()
        self.assertIsNotNone(previous.completed_at)
        self.assertEqual(previous.resolution, "Mismatch")
        self.assertEqual(
            [
                (r["item"], r["state"], r["client"], r["receipt"])
                for r in packet.history.get().receipts
            ],
            [
                (packet.items.get(document_id=doc_ids[i]).pk, state, self.access["id"], note)
                for i, state, note in [(0, "accepted", "Sale checked"), (1, "returned", "Mismatch")]
            ],
        )
        self.assertEqual(self.retrieve(path)["attachments"], [])
        for index in (1, 2):
            self.retrieve(f"{path}/files/{index}", 404)
        DispatchEdition.objects.all().update(subject="unapproved changes")
        self.retrieve(path, 409)

    def test_customer_accepts_second_attachment_before_returning_first_to_origin(self):
        pack, files, doc_ids, path = self.publish_pair()
        initial = self.retrieve(path)
        self.assertEqual(initial["files"], 2)
        self.assertEqual(len(initial["attachments"]), 2)
        self.assertNotIn("Staff note", str(initial))
        for index, (_, source) in enumerate(files, 1):
            item = initial["attachments"][index - 1]
            raw = source.encode()
            self.assertEqual(self.retrieve(f"{path}/files/{index}"), raw)
            self.assertEqual(
                (item["index"], item["checksum"], item["size"], item["result"]),
                (index, sha256(raw).hexdigest(), len(raw), "sent"),
            )

        def decide(page, index, action, note, code=200):
            self.post(
                path,
                dict(action=action, index=index, pack_version=page["pack_version"], note=note),
                code,
                version=page["version"],
            )

        decide(initial, 2, "accepted", "Packing verified")
        partial = self.retrieve(path)
        self.assertEqual(
            [(a["index"], a["result"]) for a in partial["attachments"]],
            [(1, "sent"), (2, "accepted")],
        )
        self.assertTrue(partial["pending"])
        self.assertEqual(self.extra(pack)["state"], "sent")
        decide(initial, 1, "returned", "Old packet", 409)
        decide(partial, 2, "returned", "Duplicate", 400)
        decide(partial, 1, "returned", "Invoice differs")
        final = self.retrieve(path)
        self.assertEqual((final["pending"], final["attachments"]), (False, []))
        record = Dossier.objects.get(pk=pack["id"])
        self.assertEqual(record.state, "change")
        self.assertTrue(Task.objects.filter(work_link=pack["link"], completed_at=None).exists())
        evidence = record.history.get().receipts
        expected = [
            (record.items.get(document_id=doc_ids[i]).pk, result, note, self.access["id"])
            for i, result, note in [
                (1, "accepted", "Packing verified"),
                (0, "returned", "Invoice differs"),
            ]
        ]
        self.assertEqual(
            [(r["item"], r["state"], r["receipt"], r["client"]) for r in evidence], expected
        )
        for index in (1, 2):
            self.retrieve(f"{path}/files/{index}", 404)

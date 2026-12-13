# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from email.message import EmailMessage
from unittest.mock import patch
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from ops.models import Attachment, Audit, Document, Enquiry, EnquiryReply, Quote, Shipment, Task

from .base import BusinessCase


def upload(name, raw):
    return SimpleUploadedFile(name, raw if isinstance(raw, bytes) else raw.encode())


class IntakeCase(BusinessCase):
    def setUp(self):
        super().setUp()
        self.today = timezone.localdate()
        self.client_org = self.create(
            "customers", {"name": "Lumen", "email": "sales@lumen.example"}
        )
        self.price = dict(
            mode="air",
            direction="export",
            origin="CNPVG",
            destination="DEFRA",
            category="general",
            equipment="LOOSE",
            currency="USD",
            basis="chargeable",
            valid_until=str(self.today + timedelta(days=14)),
            sell="4.2",
            buy="2.3",
            carrier="Sun",
        )
        self.letter = dict(
            sender="sales@lumen.example",
            subject="Lumen 空运出口 PVG - FRA",
            body="普货 1 x LOOSE\n品名：展示样品\n毛重：100 kg",
        )

    def send(self, data, path="inbox", code=201, version=None, **opts):
        return self.call("post", path, data, code, version, format="multipart", **opts)

    def data(self):
        item = self.send(
            {**self.letter, "file": [upload("packing.csv", "Packages,Volume\n14,1.3\n")]}
        )
        path = f"inbox/{item['id']}"
        review = self.call(
            "post",
            path + "/review",
            dict(customer=self.client_org["id"], fields=item["fields"]),
            200,
            1,
        )
        return path, review

    def quote(self, item):
        return self.create(
            "quotes",
            {
                **self.price,
                "quantity": 1,
                "customer": item["customer"],
                "enquiry": item["id"],
                "enquiry_version": item["version"],
            },
        )


class Correspondence(IntakeCase):
    def test_packet_integrity_atomicity_dedup_and_standalone(self):
        self.send(
            {"file": [upload("P.txt", "Packages: 14"), upload("bad.pdf", "Bad PDF")]}, code=400
        )
        self.assertFalse(Enquiry.objects.exists())
        self.send({"file": [upload("a.txt", "X"), upload("b.txt", "X")]}, code=400)
        self.send({"file": [upload(f"{i}.txt", str(i)) for i in range(11)]}, code=400)
        key = str(uuid4())

        def batch(reverse=False):
            files = [
                upload("packing.csv", "Packages,Gross Weight\n12,300 kg"),
                upload("packing.csv", "件数,13\n体积,2.5 CBM"),
            ]
            return {"file": files[::-1] if reverse else files}

        mail = self.send(batch(), HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(mail, self.send(batch(), HTTP_IDEMPOTENCY_KEY=key))
        self.send(batch(True), code=409)
        self.assertEqual(Attachment.objects.count(), 2)
        item = self.call("get", f"inbox/{mail['id']}")
        self.assertEqual(item["conflicts"], ["packages"])
        self.assertEqual(item["fields"], dict(weight="300", volume="2.5", packages="12"))
        self.assertEqual(item["candidates"]["packages"][1]["source"], "#2 · packing.csv")
        for index, file in enumerate(item["attachments"]):
            path = f"/api/inbox/{mail['id']}"
            original = self.client.get(f"{path}/attachment/?id={file['id']}")
            self.assertEqual(b"".join(original.streaming_content), batch()["file"][index].read())
            preview = self.client.get(f"{path}/preview/?id={file['id']}").json()
            self.assertEqual(preview["checksum"], file["checksum"])
        self.use(self.owner, self.remote)
        self.send(batch())
        self.assertEqual(Enquiry.objects.count(), 2)

    def test_amendment_invalidates_previous_offers_and_transfers_current_files(self):
        path, mail = self.data()
        first = self.quote(mail)
        path1 = f"quotes/{first['id']}"
        self.call("post", path1 + "/review", {"decision": "approved"}, 200, 1)
        second = self.quote(self.call("get", path))
        path2 = f"quotes/{second['id']}"
        change = EmailMessage()
        change["From"] = "logistics@lumen.example"
        change["Subject"] = "Revision"
        change.set_content("Please use the new list")
        change.add_attachment(
            b"Packages: 19\nVolume: 1.9 CBM",
            maintype="text",
            subtype="plain",
            filename="packing.txt",
        )
        raw = change.as_bytes()
        file = mail["attachments"][0]
        new = self.send(
            dict(
                evidence="Latest packing list confirmed on the phone",
                file=upload("updated.eml", raw),
                replaces=[str(file["id"])],
            ),
            path + "/reply",
            200,
            4,
        )
        self.assertIsNone(new["reviewed_by"])
        self.assertEqual(new["fields"]["packages"], "14")
        self.assertCountEqual(new["conflicts"], ["volume", "packages"])
        self.assertEqual(new["replies"][0]["previous"], mail["fields"])
        self.assertEqual(new["attachments"][0]["replaced_by"], new["replies"][0]["id"])
        original = self.client.get(f"/api/{path}/reply_file/?id={new['replies'][0]['id']}")
        self.assertEqual(b"".join(original.streaming_content), raw)
        self.send({"file": upload("same.eml", raw)}, code=409)
        self.assertEqual(len(new["outdated"]), 2)
        self.assertTrue(self.call("get", path1)["source_changed"])
        self.call("post", path1 + "/accept", {"evidence": "Old confirmation"}, 409, 2)
        self.call("post", path2 + "/review", {"decision": "approved"}, 409, 1)
        self.call("patch", path2, {"quantity": 2}, 409, 1)
        self.assertFalse(Shipment.objects.exists())
        sales = self.call("get", "decisions", dict(group="sales"))["results"]
        self.assertCountEqual([s["kind"] for s in sales], ["mail", "reprice", "reprice"])
        corrected = dict(fields={**mail["fields"], "packages": "19", "volume": "1.9"})
        self.call("post", path + "/review", corrected, 400, 5)
        for p, v in ((path1, 2), (path2, 1)):
            self.call("post", p + "/void", {"reason": "Customer amendment"}, 200, v)
        current = self.call(
            "post", path + "/review", dict(**corrected, confirmed=new["conflicts"]), 200, 5
        )
        fresh = self.quote(current)
        self.assertFalse(fresh["source_changed"])
        final = f"quotes/{fresh['id']}"
        self.call("post", final + "/review", {"decision": "approved"}, 200, 1)
        self.create(final + "/accept", {"evidence": "Final revision confirmed"}, version=2)
        self.assertEqual(Shipment.objects.get().packages, 19)
        self.assertEqual(Document.objects.get().kind, "packing")
        self.assertEqual(Document.objects.get().fields["packages"], "19")
        self.assertEqual(Attachment.objects.count(), 2)
        self.call(
            "post", path + "/reply", dict(evidence="fax", subject="Late reply", body="test"), 400, 8
        )

    def test_source_reply_stales_plans_and_requires_review_without_value_conflict(self):
        path, mail = self.data()
        self.create("rates", dict(self.price, valid_from=str(self.today), transit_days=2))
        prompt = dict(source=mail["id"])
        old = self.create("briefs", prompt)
        self.assertTrue(old["brief"]["offers"])
        amendment = dict(
            evidence="reply ref 12", subject="Delivery site", body="Ring the customer on arrival"
        )
        self.call("post", path + "/reply", amendment, 409, 1)
        reply = self.call("post", path + "/reply", amendment, 200, 2)
        self.call("post", path + "/reply", amendment, 409, 3)
        self.assertEqual(reply["conflicts"], [])
        self.call(
            "post",
            f"briefs/{old['id']}/execute",
            dict(choice=old["brief"]["actions"][0]["key"]),
            409,
            1,
        )
        self.assertFalse(Quote.objects.exists())
        self.assertEqual(self.create("briefs", prompt)["brief"]["block"], "amendment")
        self.assertEqual(EnquiryReply.objects.count(), 1)

    def test_missing_volume_customer_question_reply_and_deadline_rerank(self):
        for name, cost, days in [("Direct", "2.6", 2), ("Connection", "1.4", 4)]:
            self.create(
                "rates",
                dict(
                    self.price,
                    carrier=name,
                    buy=cost,
                    transit_days=days,
                    valid_from=str(self.today),
                ),
            )
        mail = self.create("inbox", self.letter)
        path = f"inbox/{mail['id']}"
        ask = self.create("briefs", dict(source=mail["id"], strategy="cost"))
        self.assertEqual(ask["brief"]["missing"], ["volume"])
        self.assertIn("体积", ask["brief"]["questions"]["zh"])
        self.assertNotIn("2.6", ask["brief"]["questions"]["en"])
        self.assertFalse(Task.objects.exists())
        sent = self.call("post", f"briefs/{ask['id']}/execute", dict(choice="collect"), 200, 1)
        self.assertEqual(Task.objects.get().customer_draft, ask["brief"]["questions"])
        due = str(self.today + timedelta(days=3))
        updated = self.send(
            dict(
                evidence="Mail from customer",
                file=upload("packing.txt", f"Volume: 1.5 CBM\nArrive by {due}"),
            ),
            path + "/reply",
            200,
            1,
        )
        self.assertEqual(updated["requests"][0]["id"], sent["task"])
        task = Task.objects.get()
        self.assertEqual(task.customer_draft, {})
        self.assertEqual(task.work_link, "/" + path)
        self.assertIsNone(task.completed_at)
        self.assertEqual(updated["fields"]["deliver_by"], due)
        self.call(
            "post",
            path + "/review",
            dict(fields=updated["fields"], customer=self.client_org["id"]),
            200,
            2,
        )
        plan = self.create(
            "briefs",
            dict(source=mail["id"], strategy="cost", deadline=str(self.today + timedelta(days=10))),
        )
        self.assertEqual(plan["brief"]["deadline"], due)
        choices = plan["brief"]["offers"]
        by_carrier = {r["carrier"]: r["eligible"] for r in choices}
        self.assertEqual(by_carrier, {"Direct": True, "Connection": False})
        self.assertEqual(len(plan["brief"]["actions"]), 1)
        result = self.call(
            "post",
            f"briefs/{plan['id']}/execute",
            dict(choice=plan["brief"]["actions"][0]["key"]),
            200,
            1,
        )
        q = self.call("get", f"quotes/{result['quote']}")
        self.assertEqual(q["carrier"], "Direct")
        self.assertEqual(q["enquiry_edition"], 1)
        self.assertEqual(q["volume"], "1.500")

    def test_local_scan_attribution_ownership_and_closed_source(self):
        png = b"\x89PNG\r\n\x1a\n"
        item = self.send({"file": upload("scan.png", png)})
        p = f"inbox/{item['id']}"
        file = item["attachments"][0]
        scan = dict(purpose="inbox", mode="vision", id=item["id"], attachment=file["id"])
        other = self.create("inbox", self.letter)
        self.call("post", "assist", dict(scan, id=other["id"]), 400)
        with patch(
            "ops.vision.recognize",
            return_value=dict(scanned=1, text="Gross weight: 900 kg\nGoods: Paper"),
        ):
            proposal = self.call("post", "assist", scan)
        self.assertEqual(proposal["fields"]["goods"], "Paper")
        self.assertFalse(self.call("get", p)["fields"])
        self.assertEqual(
            Audit.objects.get(action="vision_extract").changes["checksum"], file["checksum"]
        )
        payload = dict(fields=dict(goods="Paper", weight="800"), proposal=proposal["proposal"])
        self.use(self.member("ops"), self.workspace)
        self.call("post", p + "/review", payload, 400, 1)
        self.use(self.owner, self.workspace)
        self.call("post", p + "/review", payload, 200, 1)
        evidence = Audit.objects.get(action="review").changes
        self.assertEqual(evidence["matched"], ["goods"])
        self.assertEqual(evidence["adjusted"], ["weight"])
        update = dict(evidence="reply", body="Please update", subject="Changes")
        self.use(self.member("viewer"), self.workspace)
        self.call("post", p + "/reply", update, 403, 2)
        self.use(self.owner, self.remote)
        self.call("post", p + "/reply", update, 404, 2)
        self.use(self.owner, self.workspace)
        self.call("post", p + "/archive", dict(reason="Client cancelled"), 200, 2)
        self.call("post", p + "/reply", update, 400, 3)
        self.assertFalse(EnquiryReply.objects.exists())

    def test_customer_amendments_reach_sales_without_disclosing_quotes(self):
        from .test_pipeline import lead

        path, item = self.data()
        deal = self.create("pipeline", lead(self.client_org, enquiry=item["id"], enquiry_version=2))
        self.quote(item)
        before = self.call("get", f"pipeline/{deal['id']}")
        self.use(self.member("ops"), self.workspace)
        updated = self.call(
            "post",
            path + "/reply",
            dict(evidence="Mail L-234", body="Please see the change", subject="Change"),
            200,
            3,
        )
        self.assertEqual(updated["outdated"], [])
        self.assertIsNone(updated["opportunity"])
        self.assertEqual(self.call("get", "decisions", dict(group="sales"))["count"], 1)
        self.use(self.owner, self.workspace)
        after = self.call("get", f"pipeline/{deal['id']}")
        self.assertEqual(after["version"], before["version"] + 1)
        self.assertEqual(after["events"][0]["kind"], "supplement")
        self.assertTrue(after["offers"][0]["source_changed"])
        self.call("post", f"pipeline/{deal['id']}/sign", {}, 400, after["version"])

    def test_updated_sources_continue_from_the_signed_task_without_replaying_manual_overrides(self):
        self.create("rates", {**self.price, "transit_days": 2, "valid_from": str(self.today)})
        mail = self.create("inbox", self.letter)
        p = self.create("briefs", dict(source=mail["id"], fields={"weight": "180"}))
        path = f"briefs/{p['id']}"
        issued = self.call("post", path + "/execute", dict(choice="collect"), 200, 1)
        reply = f"inbox/{mail['id']}"
        amended = self.send(
            dict(evidence="From Lumen", file=upload("packing.txt", "Volume: 1.5 CBM")),
            reply + "/reply",
            200,
            1,
        )
        self.assertIsNone(self.call("get", path + "/changes")["token"])
        self.call(
            "post",
            reply + "/review",
            dict(fields=amended["fields"], customer=self.client_org["id"]),
            200,
            2,
        )
        view = self.call("get", path + "/changes")
        self.assertEqual(view["operation"], "continue")
        child = self.create(
            path + "/follow",
            dict(token=view["token"], reason="Verified new values"),
            version=issued["version"],
        )
        self.assertEqual(child["previous"], p["id"])
        self.assertEqual(child["brief"]["offers"][0]["carrier"], "Sun")
        self.assertEqual(child["brief"]["facts"]["weight"], amended["fields"]["weight"])
        self.assertFalse(child["inputs"]["fields"])
        self.assertFalse(Quote.objects.exists())
        self.assertEqual(Task.objects.count(), 1)
